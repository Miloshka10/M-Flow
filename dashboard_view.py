"""Presentation only: no database, roles or request mutations."""
from html import escape
from urllib.parse import urlencode
from group_assignments import student_assignment_cards
from datetime import timedelta
from deadlines import business_today, deadline_text
from interface import icon
from design_suite import stage_track
from student_plan import HomeSchedule
from grading import MAX_SCORE, load_scores, summarize
from project_stages import stage_needs_revision
from project_work import SHORT_NAMES
from navigation import task_url, page_links, paginate_projects, project_step_url, stage_editor_url


PROJECT_STATES = {
    'all': 'Все статусы',
    'work': 'В работе',
    'review': 'На проверке',
    'revision': 'Нужна доработка',
    'accepted': 'Защита принята',
}


def home_project_url(project_id):
    return f'/?project={project_id}#home-project'


def home_priority(project, states):
    tone = states.get(project['id'], {}).get('tone', 'work')
    return ({'revision': 0, 'work': 1, 'review': 2, 'accepted': 3}[tone],
            project.get('next_due', (3,)), -project['id'])


def render_due_tasks(schedule, key, period):
    def item(project, task):
        due = task['deadline_info']
        status = 'В работе' if task['status'] == 'progress' else 'К выполнению'
        if task['priority'] in ('high', 'urgent'):
            status = 'Срочно' if task['priority'] == 'urgent' else 'Важно'
        label = deadline_text(due) if key in (-1, 7) else status
        style = due['css'] if key in (-1, 7) else 'task-' + task['status']
        return f'''<li><a href="{task_url(task)}" title="{escape(deadline_text(due))}">
            <span><strong>{escape(task['title'])}</strong><small>{escape(project['name'])}</small></span>
            <span class="due-label {escape(style)}" data-priority="{escape(task['priority'] or '')}">{escape(label)}</span></a></li>'''
    rows = schedule.rows[key]
    total = schedule.counts[key]
    visible = ''.join(item(p, t) for p, t in rows)
    more = (f'<p class="student-home-note">Показано {len(rows)} из {total} задач. '
            f'<a href="/plan?when={period}">Открыть все {icon("arrow")}</a></p>' if total > len(rows) else '')
    return f'<ul class="upcoming-list">{visible}</ul>{more}'


def render_week(schedule, today):
    days = [schedule.counts[n] for n in range(7)]
    overdue, later, undated = (schedule.counts[k] for k in (-1, 7, 'undated'))
    upcoming = any(days) or overdue or later
    weekdays = ('Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс')
    selected = next((offset for offset, count in enumerate(days) if count), 0)
    week = []
    for offset, count in enumerate(days):
        date = today + timedelta(days=offset)
        weekday = weekdays[date.weekday()]
        target = f'student-week-{offset}'
        label = f'{weekday}, {date:%d.%m} · задач: {count}' + (' · сегодня' if not offset else '')
        tasks = render_due_tasks(schedule, offset, date.isoformat()) if count else '<p class="student-home-note">На этот день задач нет.</p>' if upcoming else ''
        week.append(f'''<input class="student-week-choice" type="radio" id="{target}" name="home-week-day"
            value="{date:%Y-%m-%d}" aria-label="{label}" aria-controls="{target}-tasks"
            {'checked' if offset == selected else ''}>
            <label for="{target}" class="{'student-week-today' if not offset else ''}" title="{label}">
                <span>{weekday}</span><strong>{date.day}</strong>{f'<small>{count}</small>' if count else ''}
            </label>
            <div class="student-week-panel" id="{target}-tasks">{f'<h4><a href="/plan?when={date.isoformat()}">{weekday}, {date:%d.%m} {icon("arrow")}</a></h4>{tasks}' if tasks else ''}</div>''')
    late = f'<div class="student-week-overdue"><h4>Просрочено <small>{overdue}</small></h4>{render_due_tasks(schedule, -1, 'overdue')}</div>' if overdue else ''
    future = f'<details class="student-week-later"><summary>После этой недели · {later}</summary>{render_due_tasks(schedule, 7, 'later')}</details>' if later else ''
    unscheduled = (f'<a class="day-undated" href="/plan?when=undated">{icon("tasks")} Без срока · {undated} {icon("arrow")}</a>'
                   if undated else '')
    empty = '<p class="student-home-note">Нет незавершённых задач со сроками.</p>' if not upcoming else ''
    return f'''<section class="day-calendar" aria-labelledby="upcoming-title"><div class="week-heading"><h3 id="upcoming-title">{icon('calendar')} Ближайшие 7 дней</h3>
        <a href="/plan">Мой план {icon('arrow')}</a></div>
        {late}{empty}<div class="student-week" role="group" aria-label="Дни недели">{''.join(week)}</div>
        {future}{unscheduled}</section>'''


def render_project_finish(focus, base):
    scores = []
    for assessment in focus['assessments']:
        try:
            total, grade = summarize(load_scores(assessment))
        except (ValueError, TypeError, AttributeError):
            continue
        if grade is not None:
            scores.append(f'<li><strong>{total} / {MAX_SCORE}</strong><span>{escape(assessment["teacher_name"])}</span></li>')
    score_list = f'<ul class="student-finish-scores" aria-label="Опубликованные баллы">{"".join(scores)}</ul>' if scores else ''
    return f'''<section class="home-focus student-home-focus student-finish ds-home-only" id="home-project"
        tabindex="-1" aria-labelledby="focus-name" data-home-step="completed">
        <div class="student-finish-cover">
            <span class="student-finish-mark" aria-hidden="true">{icon('check')}</span>
            <p class="student-finish-state">Проект завершён</p>
            <h2 id="focus-name">{escape(focus['project']['name'])}</h2>
            {score_list}
        </div>
        <nav aria-label="Итоги проекта" class="student-finish-links">
            <a class="btn" href="{base}/assessment">Посмотреть свои оценки {icon('arrow')}</a>
            <a class="action-link" href="{base}/stages#stage-5-result">Итоговая работа</a>
            <a class="action-link" href="{base}/defense">Видеозащита</a>
            <a class="action-link" href="{base}/finish">Сводка и паспорт</a>
        </nav>
        {render_project_path(focus['stages'], None, focus['project']['id'])}
        </section>'''


def render_project_path(stages, current, project_id):
    steps = []
    for stage, name in zip(stages, SHORT_NAMES):
        active = current is not None and stage['number'] == current['number']
        if stage['state'] == 'done':
            tone, label = 'accepted', 'Принят'
        elif not active:
            tone, label = 'locked', 'Закрыт'
        elif stage_needs_revision(stage):
            tone, label = 'revision', 'Вернули'
        elif stage['state'] == 'review':
            tone, label = 'review', 'На проверке'
        else:
            tone, label = 'work', 'В работе' if stage['state'] == 'progress' else 'Можно начать'
        marker = icon({'accepted': 'check', 'locked': 'lock', 'review': 'clock',
                       'work': 'edit', 'revision': 'return'}[tone])
        aria = ' aria-current="step"' if active else ''
        heading = escape("Документы" if stage["number"] == 5 else name)
        if tone != 'locked':
            heading = f'<a href="/next/project/{project_id}?stage={stage["number"]}"><span>{heading}</span></a>'
        steps.append(f'''<li class="student-path-step {tone}"{aria}>
            <span class="student-path-marker" aria-hidden="true">{marker}<b>{stage['number']}</b></span>
            <strong>{heading}</strong><small>{label}</small></li>''')
    return f'''<section class="student-home-path" aria-labelledby="student-path-title">
        <h3 id="student-path-title">Путь проекта</h3>
        <ol>{''.join(steps)}</ol></section>'''


def render_home_focus(focus):
    project, step, current = focus['project'], focus['step'], focus['current']
    key = step['key']
    base = f'/project/{project["id"]}'
    if key == 'assessment' and focus['assessments']:
        return render_project_finish(focus, base)
    url = project_step_url(project['id'], step)
    title, action = step['title'], step['action']
    note = ''
    secondary_url, secondary_label = base, 'Обзор проекта'
    if key == 'teacher-missing':
        note = ('Прими приглашение учителя, чтобы отправить результат.' if action == 'Принять приглашение'
                else 'Попроси владельца проекта принять приглашение учителя.')
    elif key == 'revise':
        title, action = 'Нужна доработка', 'Исправить работу'
    elif key == 'ready':
        title, action = 'Черновик готов', 'Проверить и отправить'
    elif key == 'await-review':
        title, action = 'На проверке', None
        secondary_url = stage_editor_url(project["id"], current["number"])
        secondary_label = 'Открыть результат'
    elif key == 'defense-wait':
        title, action = 'Видеозащита на проверке', None
        secondary_url, secondary_label = f'{base}/defense', 'Посмотреть видеозащиту'
    elif key == 'assessment':
        title = 'Видеозащита принята'
        action = None
        note = 'Опубликованной оценки пока нет.'

    status_tone = ('review' if key in ('await-review', 'defense-wait') else 'revision' if focus['comment']
                   else 'accepted' if key == 'assessment' else '')
    reviewer = ' · ' + escape(focus['reviewer']) if focus['reviewer'] else ''
    feedback = (f'<div class="student-home-feedback"><strong>{icon("review")} Замечание учителя{reviewer}</strong>'
                f'<p>{escape(focus["comment"])}</p></div>' if focus['comment'] else '')
    primary = f'<a class="btn" href="{escape(url, quote=True)}">{escape(action)} {icon("arrow")}</a>' if action and url else ''
    secondary = f'<a class="action-link" href="{secondary_url}">{secondary_label}</a>'
    stage_context = (f'<span class="student-home-stage">Этап {current["number"]} из {len(focus["stages"])}'
                     f' · {escape(SHORT_NAMES[current["number"] - 1])}</span>' if current else '')
    plan_size = project.get('plan_size', 0)
    tasks = (f'<a class="day-project-tasks" href="/plan?project={project["id"]}">'
             f'{icon("tasks")} В моём плане · {plan_size} {icon("arrow")}</a>' if plan_size else '')
    return f'''<section class="home-focus student-home-focus ds-home-only" id="home-project" tabindex="-1" aria-labelledby="focus-name">
        <div class="student-home-current student-home-brief" data-home-step="{key}">
            <canvas class="flow-art" aria-hidden="true" data-accepted="{sum(s['state'] == 'done' for s in focus['stages'])}"></canvas>
            <div class="student-home-identity">
                <div class="flow-meta">{stage_context}<h3 class="student-home-status {status_tone}">{escape(title)}</h3></div>
                <h2 id="focus-name">{escape(project['name'])}</h2>
                {f'<p class="student-home-note">{escape(note)}</p>' if note else ''}
                <div class="student-home-actions">{primary}{secondary}</div>
            </div>
        </div>
        {feedback}{tasks}
        {render_project_path(focus['stages'], current, project['id'])}
        </section>'''


def student_dashboard(projects, token, header, messages, results='', focus=None, results_open=False,
                      groups=(), project_states=None, today=None, class_assignments=(), schedule=None,
                      project_query='', project_status='all', project_page_number='1', home_project=None):
    project_states = project_states or {}
    selected_id = focus['project']['id'] if focus else None
    project_view = bool(project_query or project_status != 'all' or project_page_number != '1')
    query = project_query.casefold()
    matching = [p for p in projects if query in p['name'].casefold()
                and (project_status == 'all' or project_states.get(p['id'], {}).get('tone') == project_status)]
    visible, page, pages = paginate_projects(matching, project_page_number)
    home_params = {'project': home_project} if home_project else {}
    project_params = dict(home_params)
    if project_query:
        project_params['project_q'] = project_query
    if project_status != 'all':
        project_params['project_state'] = project_status
    reset_url = ('/?' + urlencode(home_params) if home_params else '/') + '#my-projects'
    cards = []
    for p in visible:
        percent = round(p['done'] / p['total'] * 100) if p['total'] else 0
        state = project_states.get(p['id'], dict(label='В работе', tone='work', stages_done=0))
        selected = ' aria-current="true"' if p['id'] == selected_id else ''
        details = f'{p["done"]} из {p["total"]} задач выполнено · {percent}%' if p['total'] else 'Задачи ещё не добавлены'
        overdue = f' <span class="tile-alert">· Просрочено: {p["overdue"]}</span>' if p['overdue'] else ''
        focus_url = home_project_url(p['id'])
        project_url = f'/project/{p["id"]}'
        cards.append(f'''<article class="ds-project-card">
            <a class="project-row project-tile" href="{project_url if project_view else focus_url}" data-project-url="{project_url}"{selected}
                data-project-home-url="{focus_url}">
                <div class="ds-project-identity"><span class="tile-folder">{icon('folder')}</span>
                    <div><h3>{escape(p['name'])}</h3><span class="ds-project-meta">{details}{overdue}</span></div>
                </div>
                <span class="ui-state {state['tone']}">{escape(state['label'])}</span>
                <div class="ds-row-progress">{stage_track(state['stages_done'])}<span class="ds-stage-count">Принято {state['stages_done']} из 5 этапов</span></div>
            </a></article>''')
    create = f'''<details id="project-create" class="project-create"><summary>{icon('plus')} Новый проект</summary>
        <form id="project-form" class="new-project show" action="/add_project" method="post">
        <input type="hidden" name="csrf_token" value="{escape(token, quote=True)}"><label for="project-name">Название проекта</label>
        <input id="project-name" name="name" maxlength="80" required>
        <button type="submit" data-ui-icon="plus">Создать</button></form></details>'''
    attention = ''
    if focus:
        hero = render_home_focus(focus)
        others = sorted((p for p in projects if p['id'] != selected_id and p['id'] in project_states),
                        key=lambda p: home_priority(p, project_states))
        review_items = ''.join(f'''<li><a href="{home_project_url(p['id'])}"><strong>{escape(p['name'])}</strong>
            <span class="ui-state {state['tone']}">{escape(state['label'])}</span>{icon('arrow')}</a></li>'''
            for p in others[:5] for state in [project_states[p['id']]])
        if review_items:
            attention = f'''<section class="flow-reviews" aria-labelledby="attention-title">
                <div class="reviews-heading"><h2 id="attention-title">{icon('folder')} Другие работы</h2>
                <a class="action-link" href="{escape(reset_url, quote=True)}">Все проекты {icon("arrow")}</a></div>
                <ul class="upcoming-list student-home-reviews">{review_items}</ul></section>'''
    elif not class_assignments:
        hero = '''<section class="home-focus student-home-focus ds-home-only" aria-labelledby="empty-home-title">
            <div class="student-home-current"><canvas class="flow-art" aria-hidden="true"></canvas>
            <div class="student-home-identity"><h2 id="empty-home-title">С чего начнём?</h2>
            <div class="student-home-actions"><a class="btn" href="/groups?join=1#group-code">Ввести код группы</a>
            <a class="action-link" href="#project-create" data-open-project>Создать проект</a></div></div></div></section>'''
    else:
        hero = ''
    state_options = ''.join(f'<option value="{value}"{" selected" if project_status == value else ""}>{label}</option>'
                            for value, label in PROJECT_STATES.items())
    reset = (f'<a class="action-link" href="{escape(reset_url, quote=True)}">Сбросить</a>'
             if project_query or project_status != 'all' else '')
    active_project = f'<input type="hidden" name="project" value="{home_project}">' if home_project else ''
    tools = f'''<form class="project-list-tools" method="get" action="/#my-projects" aria-label="Поиск и фильтры проектов">
        {active_project}
        <label>Поиск проектов<input type="search" name="project_q" maxlength="100" placeholder="Название проекта"
            value="{escape(project_query, quote=True)}"></label>
        <label>Статус<select name="project_state">{state_options}</select></label>
        <div class="project-list-actions"><button type="submit">{icon('search')} Найти</button>{reset}</div>
        </form>''' if projects else ''
    if cards:
        project_rows = f'''<div class="ds-project-columns" aria-hidden="true"><span>Проект</span><span>Состояние</span><span>Этапы</span></div>
            <div class="projects-list project-grid">{''.join(cards)}</div>'''
    else:
        project_rows = '<p class="project-list-empty">Проекты не найдены.</p>' if projects else '<p class="project-list-empty">У тебя пока нет проектов.</p>'
    pagination = page_links('/', page, page < pages, project_params, '#my-projects',
                            page_key='project_page', page_total=pages)
    count_text = f'Найдено {len(matching)} из {len(projects)}' if project_query or project_status != 'all' else f'Всего {len(projects)}'
    count = f'<p class="project-list-count">{count_text}</p>' if projects else ''
    projects_html = f'''<section class="workspace-projects" id="my-projects" data-empty="{int(not projects)}" aria-label="Мои проекты">
        <div class="ds-project-head"><h2>Мои проекты</h2>{create}</div>
        {tools}{count}{project_rows}{pagination}
        <nav class="project-people-links" aria-label="Участники и приглашения">
        <a class="action-link" href="/teams#people">{icon('team')} Найти участников</a>
        <a class="action-link" href="/teams#team-invitations">{icon('bell')} Приглашения в команды</a>
        </nav></section>'''
    group_cards = ''.join(f'<a class="ui-group-teaser" href="/groups/{g["id"]}"><h3>{escape(g["name"])}</h3><p>{escape(g["teacher_name"])}</p></a>' for g in list(groups)[:3])
    groups_html = (f'<details class="ds-home-groups ds-home-only"><summary>Учебные группы</summary>{group_cards}</details>'
                   if group_cards else '')
    class_work = (f'''<section class="ui-agenda student-home-agenda ds-home-only" aria-labelledby="class-work-title">
        <div class="ds-project-head"><h2 id="class-work-title">Задания групп</h2>
        <a class="action-link" href="/groups/assignments">Все задания {icon('arrow')}</a></div>
        {student_assignment_cards(class_assignments)}</section>''' if class_assignments else '')
    day = today or business_today()
    if focus:
        planner = f'''<div class="student-home-agenda ds-home-only flow-planner">
            {hero}{render_week(schedule or HomeSchedule(), day)}
            <div class="day-more">{class_work}{attention}</div></div>'''
    else:
        planner = hero + class_work
    secondary = f'<details class="home-details" {"open" if results_open else ""}><summary data-ui-icon="results">Мои результаты</summary>{results}</details>'
    view, title = ('results', 'Мои результаты') if results_open else ('projects', 'Мои проекты') if project_view else ('home', 'Главная')
    months = ('января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря')
    return f'''<div class="container workspace student-workspace">{header}<main id="main-content" class="simple-home" data-suite-dashboard data-suite-view="{view}">
        <div class="flow-title"><h1 id="dashboard-title" tabindex="-1" data-home-title="Главная">{title}</h1>
        <time datetime="{day.isoformat()}">{icon('calendar')} {day.day} {months[day.month - 1]}</time></div>{messages}
        {planner}{projects_html}{groups_html}{secondary}</main></div>'''
