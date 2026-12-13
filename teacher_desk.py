"""Teacher workspace. Render only projects and group signals already scoped by the caller."""
from html import escape

from deadlines import TIMEZONE_LABEL
from interface import icon
from navigation import center_url, page_links, paginate_projects
from project_stages import stage_label
from teacher_queue import (WORK_KINDS, WORK_SORTS, matches_focus, project_matches, queue_page,
                           render_queue, entries, repeat_submission)


FOCUS = {
    'all': 'Все проекты', 'overdue': 'Просрочены задачи учеников',
    'review': 'Ожидают моей проверки', 'revision': 'На доработке у учеников',
    'attention': 'Требуют внимания', 'done': 'Все задачи выполнены',
}


def percent(done, total):
    return round(done / total * 100) if total else 0


def render_class_desk(classes):
    if not classes:
        return ''
    cards = []
    for group in classes:
        gid = group["id"]
        signals = []
        if group['pending']:
            signals.append(f'<a href="/teacher/review?group={gid}">{icon("review")} Проверить · {group["pending"]}</a>')
        if group['returned']:
            signals.append(f'<span>На доработке · {group["returned"]}</span>')
        if group['overdue']:
            signals.append(f'<span class="desk-late">Просрочено задач · {group["overdue"]}</span>')
        details = f'<div class="desk-class-status">{"".join(signals)}</div>' if signals else ''
        cards.append(f'''<div class="desk-class">
            <a href="/groups/{gid}">{icon("groups")}<span>{escape(group["name"])}</span>
            <small>Учеников: {group["members"]}</small>{icon("arrow")}</a>{details}</div>''')
    return (f'<section class="teacher-classes" aria-label="Мои классы"><header><h2>Мои классы</h2>'
            f'<a href="/groups">Все группы {icon("arrow")}</a></header>{"".join(cards)}</section>')


def first_steps(connect):
    return f'''<section class="desk-start"><h2>Первые работы</h2>
        <p>Создайте приглашение в разделе «Руководство». Передайте код ученику и подтвердите его проект.</p>
        <div>{connect}<a href="/teacher/review">{icon("review")} Все проверки</a></div></section>'''


def primary_action(count, classes):
    if count:
        return f'<a class="btn" href="/teacher/review">{icon("review")} Все проверки</a>'
    if len(classes) == 1:
        return f'<a class="btn" href="/groups/{classes[0]["id"]}">{icon("groups")} Открыть класс</a>'
    if classes:
        return f'<a class="btn" href="/groups">{icon("groups")} Мои классы</a>'
    return f'<a class="btn" href="/groups?create=1#new-group">{icon("plus")} Создать класс</a>'


def render_attention_task(project_id, item):
    task = item["task"]
    return f'''
        <div class="t-edit">
            <span class="t-title">{escape(task["title"])}</span>
            <span class="t-reason">{escape(" · ".join(item["reasons"]))}</span>
            <a class="back" href="/project/{project_id}#task-{task['id']}">Открыть задачу {icon('arrow')}</a>
        </div>'''


def render_teacher_project(project, csrf):

    counts = project["counts"]
    health_labels = {"overdue": "Просрочены задачи", "attention": "Требует внимания",
                     "done": "Задачи завершены", "normal": "Всё по плану", "empty": "Нет задач"}
    health = project["health"]
    # A submission is waiting on the teacher. Its owner is not late.
    if project['needs_review']:
        health = 'review'
        health_labels[health] = 'На проверке'
    elif project['needs_revision']:
        health = 'revision'
        health_labels[health] = 'На доработке'
    elif project['defense']['state'] == 'accepted' and project['completed_stages'] == 5:
        health = 'done'
        health_labels[health] = 'Защита принята'
    stage = project["current_stage"]
    decision = ''
    if project['needs_review']:
        key = (f'stage-{project["id"]}-{stage["number"]}' if stage and stage['state'] == 'review'
               else f'defense-{project["id"]}')
        decision = f'<a class="teacher-board-link" href="{center_url(work=key, detail=True)}">Проверить работу {icon("arrow")}</a>'
    elif project['defense']['state'] == 'accepted':
        decision = f'<a class="teacher-board-link" href="/project/{project["id"]}/assessment">К оценкам {icon("assessment")}</a>'
    stage_note = (f'Текущий этап {stage["number"]}: {escape(stage["title"])} · {stage_label(stage)}'
                  if stage else 'Все пять этапов приняты учителем')
    ownership_form = ''
    if project['legacy_owner']:
        options = ''.join(f'<option value="{student["id"]}">{escape(student["name"])}</option>' for student in project['students'])
        ownership_form = ('<p>У проекта пока нет ученика-владельца. Вы сможете проверять работы и после передачи проекта.</p>'
                       + f'<form method="post" action="/project/{project["id"]}/transfer">{csrf}<label>Ученик-владелец<select name="student_id"><option value="">Выберите ученика</option>{options}</select></label><label>Или логин ученика<input name="student_username" maxlength="30" placeholder="Если ученика пока нет в проекте"></label><button type="submit" data-ui-icon="arrow">Передать проект ученику</button></form>')
    overdue_chip = (
        f'<span class="t-chip bad">Просрочено: {counts["overdue"]}</span>'
        if counts["overdue"] else
        '<span class="t-chip">Просроченных нет</span>'
    )

    rows = ""

    for student in project["students"]:

        student_percent = percent(student["done"], student["total"])
        note = (
            "нет задач" if student["total"] == 0
            else f'{student["done"]} из {student["total"]}'
        )
        overdue = (
            f'<span class="t-chip bad">{student["overdue"]}</span>'
            if student["overdue"] else "—"
        )

        rows += f"""
        <tr>
            <td data-label="Ученик"><b>{escape(student["name"])}</b></td>
            <td data-label="Прогресс"><div class="t-bar"><div style="width: {student_percent}%"></div></div></td>
            <td data-label="Выполнено">{note} · {student_percent}%</td>
            <td data-label="Просрочено">{overdue}</td>
        </tr>
        """

    students_html = (
        f"""
        <table class="t-table">
            <tr><th>Ученик</th><th>Прогресс</th><th>Выполнено</th><th>Просрочено</th></tr>
            {rows}
        </table>
        """
        if rows else
        '<p class="t-muted">В проекте пока нет учеников. '
        'Ученик-владелец формирует команду на странице проекта.</p>'
    )

    attention_html = ""

    if project["attention"]:
        items = "".join(
            render_attention_task(project["id"], item)
            for item in project["attention"]
        )
        attention_html = f'<div class="t-sub">Требуют внимания</div>{items}<a class="action-link" href="/project/{project["id"]}#task-board">Все задачи {icon("arrow")}</a>'

    return f"""
    <section class="t-project">
        <div class="t-project-head">
            <div class="teacher-project-heading">
                <h2>{escape(project["name"])}</h2>
                <p class="teacher-project-meta">Принято {project["completed_stages"]} из 5 этапов · Готово {counts["done"]} из {project["total"]} задач{f' · <span class="desk-late">Просрочено: {counts["overdue"]}</span>' if counts['overdue'] else ''}</p>
            </div>
            <div class="teacher-project-actions">
                <span class="teacher-health {health}">{health_labels[health]}</span>{decision}
                <a href="/project/{project["id"]}" class="teacher-board-link">Открыть проект {icon('arrow')}</a>
            </div>
        </div>
        <details class="ui-project-more"><summary>Этапы, команда и задачи</summary>
        <nav class="teacher-project-links" aria-label="Разделы проекта">
            <a href="/project/{project["id"]}/stages" class="teacher-board-link">Этапы {icon('arrow')}</a>
            <a href="/project/{project["id"]}/team" class="teacher-board-link">Команда {icon('arrow')}</a>
            <a href="/project/{project["id"]}/defense" class="teacher-board-link">Видеозащита {icon('arrow')}</a>
            <a href="/project/{project["id"]}/assessment" class="teacher-board-link">Оценивание {icon('arrow')}</a>
        </nav>
        <p class="t-muted">{stage_note}</p><p class="t-muted">Видеозащита: {project['defense_state']}</p>{ownership_form}
        <div class="t-chips">
            <span class="t-chip">Новые: {counts["todo"]}</span>
            <span class="t-chip">В работе: {counts["progress"]}</span>
            <span class="t-chip">Готово: {counts["done"]}</span>
            {overdue_chip}
            <span class="t-chip">Без ответственного: {counts["unassigned"]}</span>
        </div>
        <div class="t-bar"><div style="width: {project["progress"]}%"></div></div>
        <p class="t-muted">{counts["done"]} из {project["total"]} задач · {project["progress"]}%</p>
        <details class="teacher-students"><summary>Прогресс учеников ({len(project["students"])})</summary>
            <div class="teacher-table-scroll">{students_html}</div>
        </details>
        {attention_html}</details>
    </section>
    """


def render_cabinet(overview, classes, args, project_id, csrf, messages):
    query = args.get('q', '').strip()[:100]
    focus = args.get('focus', 'all')
    if focus not in FOCUS:
        focus = 'all'
    kind = args.get('kind', 'all')
    kind = kind if kind in WORK_KINDS else 'all'
    sort = args.get('sort', 'oldest')
    sort = sort if sort in WORK_SORTS else 'oldest'
    try:
        page = max(1, int(args.get('page', '1')))
    except ValueError:
        page = 1
    query_folded = query.casefold()
    visible_projects = [
        project for project in overview
        if project_matches(project, query_folded)
        and (project_id is None or project['id'] == project_id)
        and matches_focus(project, focus)
    ]
    queue = queue_page(visible_projects, kind, sort, page, query_folded)
    project_rows, project_page_number, project_pages = paginate_projects(visible_projects, args.get('project_page', '1'))
    filter_params = dict(q=query, focus=focus, kind=kind, project=project_id, sort=sort)
    queue_params = dict(filter_params)
    if project_page_number > 1:
        queue_params['project_page'] = project_page_number
    queue_html = render_queue(queue, queue_params, has_projects=bool(overview))
    kind_options = ''.join(f'<option value="{v}" {"selected" if kind == v else ""}>{label}</option>'
                           for v, label in WORK_KINDS.items())
    sort_options = ''.join(f'<option value="{v}" {"selected" if sort == v else ""}>{label}</option>'
                           for v, label in WORK_SORTS.items())
    project_options = '<option value="">Все проекты</option>' + ''.join(
        f'<option value="{p["id"]}" {"selected" if project_id == p["id"] else ""}>{escape(p["name"])}</option>'
        for p in overview)

    total_tasks = sum(p["total"] for p in overview)
    done_tasks = sum(p["counts"]["done"] for p in overview)
    overdue_tasks = sum(p["counts"]["overdue"] for p in overview)
    soon_tasks = sum(p["counts"]["soon"] for p in overview)
    unassigned_tasks = sum(p["counts"]["unassigned"] for p in overview)
    student_ids = {
        s["id"] for p in overview for s in p["students"]
    }

    projects_html = "".join(
        render_teacher_project(project, csrf) for project in project_rows
    ) or ("""
        <div class="empty">
            <h3>Ничего не найдено</h3>
            <p>Измените запрос или <a href="/teacher#teacher-projects">сбросьте фильтры</a>.</p>
        </div>
    """ if overview else """
        <div class="empty">
            <h3>Ваше рабочее пространство готово</h3>
            <p>Подключите проект ученика, чтобы следить за этапами и сроками.</p>
        </div>
    """)

    focus_options = "".join(
        f'<option value="{value}" {"selected" if focus == value else ""}>{label}</option>'
        for value, label in FOCUS.items()
    )
    list_params = {key: value for key, value in filter_params.items() if value not in (None, '')}
    list_params['page'] = queue['page']
    list_links = page_links('/teacher', project_page_number, project_page_number < project_pages,
                            list_params, '#teacher-projects',
                            page_key='project_page', page_total=project_pages)
    id_input = f'<input type="hidden" name="project" value="{project_id}">' if project_id else ''
    project_tools = f"""<form class="project-list-tools" method="get" action="/teacher#teacher-projects"
            aria-label="Поиск и фильтры проектов">
        {id_input}<input type="hidden" name="kind" value="{kind}"><input type="hidden" name="sort" value="{sort}">
        <label>Поиск проектов<input type="search" name="q" maxlength="100" placeholder="Проект или ученик"
            value="{escape(query, quote=True)}"></label>
        <label>Состояние<select name="focus">{focus_options}</select></label>
        <div class="project-list-actions"><button type="submit">{icon('search')} Найти</button>
        {'<a href="/teacher#teacher-projects" class="action-link">Сбросить</a>' if query or focus != 'all' or project_id else ''}</div>
        </form>""" if overview else ''
    attention_items = sorted(
        [(project, item) for project in visible_projects for item in project["attention"]
         if focus not in ('review', 'revision') and (focus != 'overdue' or item['task']['status'] != 'done' and item['sort'] < 0)],
        key=lambda pair: pair[1]["sort"]
    )[:6]
    attention_html = "".join(
        f'''<a class="teacher-attention-item" data-urgency="{'overdue' if item['sort'] < 0 else 'upcoming'}" href="/project/{project["id"]}#task-{item["task"]["id"]}">
            <strong>{escape(item["task"]["title"])}</strong>
            <span>{escape(project["name"])}{(' · ' + escape(item['task']['assignee_name'])) if item['task']['assignee_name'] else ''}</span>
            <small>{escape(" · ".join(item["reasons"]))}</small>
        </a>'''
        for project, item in attention_items
    ) or '<p class="t-muted">В выбранных проектах нет задач, требующих внимания.</p>'
    attention_title = 'Просроченные задачи учеников' if focus == 'overdue' else 'Сроки и назначение задач'

    overdue_class = "warn" if overdue_tasks else ""
    review_count = sum(p['pending_count'] for p in overview)
    revise_count = sum(p['needs_revision'] for p in overview)
    repeat_count = sum(repeat_submission(item) for p in overview if p['needs_review'] for item in entries(p))
    repeat_link = (f'<a href="/teacher?kind=repeat#review-queue">{icon("return")} Повторные · {repeat_count}</a>'
                   if repeat_count and kind != 'repeat' else '')
    if kind == 'repeat':
        repeat_link = '<a href="/teacher#review-queue">Все работы</a>'
    revision = (f'<a href="/teacher?focus=revision#teacher-projects" class="desk-revision">'
                f'{icon("return")} На доработке у учеников <strong>{revise_count}</strong>{icon("arrow")}</a>'
                if revise_count else '')
    active_filters = query or focus != 'all' or kind != 'all' or sort != 'oldest' or project_id is not None
    caption = f' · найдено {queue["total"]}' if active_filters else ''
    classes_html = render_class_desk(classes)
    connect = f'<a class="action-link" href="/supervision">{icon("link")} Подключить проект</a>'
    return f"""
        <section class="teacher-hero workspace-hero">
            <canvas class="flow-art" aria-hidden="true"></canvas>
            <h1>Кабинет учителя</h1>
            {primary_action(review_count, classes)}
        </section>
        {messages}
        {classes_html if not overview else ''}
        <div class="teacher-activity" {'hidden' if not overview else ''}>
            <div class="t-stats">
                <a class="t-stat" href="/teacher/review"><strong data-review-count="{review_count}">{review_count}</strong><span>На проверке</span></a>
                <a class="t-stat" href="/teacher#teacher-projects"><strong>{len(overview)}</strong><span>Проекты</span></a>
                <div class="t-stat"><strong>{len(student_ids)}</strong><span>Ученики</span></div>
                <a class="t-stat {overdue_class}" href="/teacher?focus=overdue#task-attention"><strong>{overdue_tasks}</strong><span>Просрочено</span></a>
            </div>
            <div class="teacher-dashboard-grid">
                <section class="teacher-panel review-panel">
                    <header class="desk-stream-head"><h2>Очередь работ</h2>{repeat_link}</header>
                    <details class="ui-teacher-filters" {'open' if active_filters and kind != 'repeat' else ''}>
                        <summary data-ui-icon="filter">Поиск и фильтры работ{caption}</summary>
                        <form class="teacher-filters" method="get" action="/teacher#review-queue">
                            <label>Поиск<input type="search" name="q" value="{escape(query, quote=True)}" maxlength="100"
                                aria-label="Поиск проекта, автора или работы" placeholder="Проект, автор или работа"></label>
                            <label><span id="queue-focus-label">Состояние проектов</span><select name="focus" aria-labelledby="queue-focus-label">{focus_options}</select></label>
                            <label><span id="queue-project-label">Проект очереди</span><select name="project" aria-labelledby="queue-project-label">{project_options}</select></label>
                            <label><span id="queue-kind-label">Тип работы</span><select name="kind" aria-labelledby="queue-kind-label">{kind_options}</select></label>
                            <label><span id="queue-sort-label">Порядок отправки работ</span><select name="sort" aria-labelledby="queue-sort-label">{sort_options}</select></label>
                            <div><button type="submit" data-ui-icon="filter">Показать</button>
                            <a href="/teacher" class="back">Сбросить</a></div>
                        </form>
                    </details>
                    <div id="review-queue" tabindex="-1">{queue_html}</div>
                </section>
                <div class="desk-aside">
                    {classes_html if overview else ''}
                    {revision}
                    <section class="teacher-panel" id="task-attention"><h2>{attention_title}</h2>{attention_html}
                        <details class="teacher-signal-strip"><summary>Сводка задач</summary>
                            <span>Выполнено задач: <b>{done_tasks} из {total_tasks}</b> · {percent(done_tasks, total_tasks)}%</span>
                            <span>В ближайшие 3 дня: <b>{soon_tasks}</b></span>
                            <span>Без ответственного: <b>{unassigned_tasks}</b></span>
                            <span>Сроки задач: {TIMEZONE_LABEL}. Ожидание проверки — не просрочка сдачи.</span>
                        </details>
                    </section>
                    {connect if overview else ''}
                </div>
            </div>
        </div>
        {first_steps(connect) if not overview else ''}
        <details class="ds-teacher-projects" id="teacher-projects"
            {'open' if project_page_number > 1 or query or focus != 'all' or project_id else ''}>
            <summary>Проекты учеников</summary>
            {project_tools}<p class="project-list-count">Показано {len(project_rows)} из {len(overview)}{f" · Найдено {len(visible_projects)}" if len(visible_projects) != len(overview) else ""}</p>
            {projects_html}{list_links}
        </details>
        <details class="teacher-panel ds-guide"><summary>Как подключиться к проекту</summary>
            <p>Передайте код ученику. Когда владелец проекта примет приглашение, подтвердите сопровождение.</p>
            <a class="teacher-primary-link" href="/supervision">Руководитель проекта {icon("arrow")}</a></details>"""
