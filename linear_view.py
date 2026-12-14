"""Incremental Linear-style presentation. Reads only; existing forms own all writes."""
from collections import defaultdict
from contextlib import closing
from html import escape
import json

from flask import get_flashed_messages, request
import material_notes
import project_criteria
from submission_attachments import attachment_metadata
from interface import APPEARANCE_VERSION, appearance_assets, icon, theme_button
from navigation import page_links, paginate_projects, stage_editor_url, center_url
from deadlines import business_today, format_timestamp, deadline_info, deadline_text, task_sort_key
from design_suite import initials
from project_stages import get_stages, stages_from_rows, stage_summary, stage_needs_revision, presentation_link, render_stages, STAGE_DESCRIPTIONS
from work_history import event_context, recent_history, EVENTS

NAMES = ('Тема', 'Работа 1', 'Работа 2', 'Работа 3', 'Документы')
SCRIPT_VERSION = '20261214-materials'
SIDEBAR_PROJECTS = 6


def stage_status(stage):
    if stage_needs_revision(stage):
        return 'returned'
    return 'progress' if stage['state'] == 'todo' else stage['state']


def stage_model(stages):
    _, current = stage_summary(stages)
    return [dict(name=NAMES[i], status='locked' if current and s['number'] > current['number'] else
                 stage_status(s))
            for i, s in enumerate(stages)]


def status_name(status):
    return {'locked': 'Пока закрыт', 'done': 'Этап принят', 'review': 'На проверке',
            'returned': 'На доработке', 'progress': 'В работе'}[status]


def document(title, body):
    upload_script = '<link rel="stylesheet" href="/static/stage-upload.css?v=3"><script defer src="/static/stage-editor.js?v=1"></script><script defer src="/static/stage-upload.js?v=4"></script>' if ' data-stage-draft=' in body else ''
    return (f'<!doctype html><html lang="ru" data-theme="dark"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(title)} — M-Flow</title>{appearance_assets()}'
            f'<link rel="stylesheet" href="/static/linear-ui.css?v={APPEARANCE_VERSION}-desk3">'
            '<link rel="stylesheet" href="/static/project-list.css?v=1">'
            '<link rel="stylesheet" href="/static/flow.css?v=8">'
            '<script defer src="/static/flow.js?v=1"></script>'
            '<script defer src="/static/form-guard.js?v=20261214"></script>'
            f'{upload_script}<link rel="stylesheet" href="/static/studio.css?v=2">'
            f'<script type="module" src="/static/linear-ui.js?v={SCRIPT_VERSION}"></script></head>'
            f'<body data-linear-view><a class="skip-link" href="#linear-main">Перейти к содержанию</a>{body}</body></html>')


def sidebar(user, projects, pid=None, stages=None, selected=0, tab='result'):
    links = ''.join(f'<a class="lx-nav-row" href="/next/project/{p["id"]}" '
                    f'data-active="{str(p["id"] == pid).lower()}" title="{escape(p["name"], quote=True)}">{icon("folder")}<span>{escape(p["name"])}</span></a>'
                    for p in projects[:SIDEBAR_PROJECTS])
    steps = ''
    if stages:
        stage_icons = {'done': 'check', 'locked': 'lock', 'review': 'clock',
                       'progress': 'edit', 'returned': 'return'}
        steps = '<div class="lx-nav-group"><span class="lx-nav-label">Этапы проекта</span>' + ''.join(
            f'<a class="lx-nav-row" href="?stage={i+1}&amp;tab={tab}" data-stage-link="{i}" aria-label="Этап {i+1}: {s["name"]}" '
            f'aria-current="{"step" if i == selected else "false"}" {"aria-disabled=true tabindex=-1" if s["status"] == "locked" else ""}>'
            f'{icon(stage_icons[s["status"]])}<span>{s["name"]}</span><small>{i+1}</small></a>'
            for i, s in enumerate(stages)) + '</div>'
    home = '/teacher' if user['role'] == 'teacher' else '/'
    content = (f'<div class="lx-sidebar-top"><a class="lx-workspace-switch" href="/next">M-FLOW.</a></div>'
               '<div class="lx-sidebar-scroll"><nav class="lx-nav-rows lx-nav-primary" aria-label="Разделы">'
               f'<a class="lx-nav-row" href="/next">{icon("folder")}<span>Проекты</span></a>'
               f'<a class="lx-nav-row" href="{"/teacher/review" if user["role"] == "teacher" else "/teams"}">{icon("review" if user["role"] == "teacher" else "team")}<span>{"Все проверки" if user["role"] == "teacher" else "Команды"}</span></a>'
               f'<a class="lx-nav-row" href="/groups">{icon("groups")}<span>Учебные группы</span></a></nav>{steps}'
               f'<div class="lx-nav-group"><span class="lx-nav-label">Быстрый доступ</span>{links or "<p class=lw-muted>Проектов пока нет</p>"}</div></div>'
               f'<div class="lx-sidebar-bottom"><a class="lx-nav-row" href="{home}">{icon("home")} {"Кабинет" if user["role"] == "teacher" else "Главная"}</a>'
               f'<a class="lx-sidebar-account" href="/profile"><span class="lx-avatar">{escape(user["username"][:2].upper())}</span><span>{escape(user["username"])}</span></a>'
               '</div>')
    return (f'<aside class="lx-sidebar" aria-label="Навигация">{content}</aside>'
            '<button class="ln-menu-button lx-icon-button" data-open-nav aria-label="Открыть навигацию">' + icon('menu') + '</button>'
            f'<dialog class="ln-nav-dialog" aria-label="Навигация"><button class="ln-close lx-icon-button" data-close-nav aria-label="Закрыть навигацию">{icon("close")}</button>{content}</dialog>')


def orbit(stages, selected, pid):
    accepted = next((i for i, s in enumerate(stages) if s['status'] != 'done'), len(stages))
    data = escape(json.dumps(stages, ensure_ascii=False), quote=True)
    nodes = ''.join(f'<button type="button" class="po-node-hit" data-node="{i}" hidden aria-label="Узел этапа «{s["name"]}»"></button>' for i, s in enumerate(stages))
    steps = ''.join(f'<button type="button" data-stage-link="{i}" {"disabled" if s["status"] == "locked" else ""} aria-current="{"step" if i == selected else "false"}"><span class="po-step-mark">{icon("check") if s["status"] == "done" else str(i+1).zfill(2)}</span><span>{s["name"]}</span></button>' for i, s in enumerate(stages))
    return (f'<figure class="po-figure" data-orbit data-stages="{data}" data-selected="{selected}" data-seed="{pid}">'
            '<div class="po-topline"><span>Структура проекта</span><div>'
            f'<button class="po-motion" data-reset-orbit aria-label="Сбросить поворот структуры" disabled>{icon("return")}</button>'
            '<button class="po-motion" data-pause-orbit aria-label="Приостановить движение структуры" aria-pressed="false">Пауза</button></div></div>'
            f'<div class="po-scene" role="group" aria-label="Структура проекта: принято {accepted} из 5 этапов">'
            '<canvas tabindex="0" role="img" aria-label="Орбитальная структура. Перетаскивайте для поворота; стрелки — повернуть, Home — сбросить вид."></canvas>'
            f'{nodes}<div class="po-hover-detail" data-orbit-detail hidden role="status"></div>'
            f'<span class="po-coordinate po-coordinate-left" aria-hidden="true">M—{pid:03}</span><span class="po-coordinate po-coordinate-right" aria-hidden="true">{accepted:02} / 05</span></div>'
            f'<figcaption class="po-caption"><span class="po-progress-copy"><span class="po-status-dot"></span>{"Проект собран" if accepted == 5 else f"Принято {accepted} из 5 этапов"}</span><span>Потяни, чтобы повернуть</span></figcaption>'
            f'<nav class="po-stages" aria-label="Этапы структуры">{steps}</nav></figure>')


def task_due(task, today):
    info = deadline_info(task['deadline'], task['status'], today)
    if not info['active']:
        return ''
    return f'<small class="studio-due {info["css"]}">{escape(deadline_text(info))}</small>'


def stage_file_links(pid, files):
    file_links = ''.join(
        f'<li><a href="/project/{pid}/attachments/{file["id"]}/preview">{icon("folder")}{escape(file["filename"])}</a></li>'
        for file in files)
    return (f'<section class="studio-tool"><h2>Файлы сдачи</h2><ul>{file_links}</ul></section>'
            if files else '')


def teacher_stage_tools(pid, stage, status, files):
    if status == 'done':
        return stage_file_links(pid, files)
    if status != 'review':
        return ''
    author = escape(stage['author_name'] or 'Участник проекта')
    stamp = format_timestamp(stage['updated_at']) if stage['updated_at'] else ''
    return (f'<section class="studio-tool desk-submission"><h2>Сдача этапа</h2>'
            f'<p>{icon("profile")} {author}</p>'
            + (f'<small>Отправлено {stamp}</small>' if stamp else '') + '</section>'
            + stage_file_links(pid, files))


def student_stage_tools(pid, number, tasks, files, student_id, today):
    stage_tasks = [task for task in tasks if task['stage_number'] == number]
    mine = [task for task in stage_tasks if task['assignee_id'] == student_id and task['status'] != 'done']
    mine.sort(key=lambda t: task_sort_key(t, 'deadline'))
    task_links = ''.join(
        f'<li><a href="/project/{pid}?view_stage={number}#task-{task["id"]}">{icon("clock" if task["status"] == "progress" else "tasks")}<span>{escape(task["title"])}{task_due(task, today)}</span></a></li>'
        for task in mine[:4])
    return (f'<section class="studio-tool"><h2>Мои задачи <small>{len(mine)}</small></h2>'
            + (f'<ul>{task_links}</ul>' if mine else '<p>Нет открытых задач на этом этапе.</p>')
            + f'<a class="studio-tool-link" data-stage-tasks href="?stage={number}&amp;tab=tasks&amp;scope=stage">Задачи этапа {icon("arrow")}</a></section>'
            + stage_file_links(pid, files))


def task_panel(pid, tasks, user, selected, owner, today):
    stage = selected + 1
    create = (f'<a class="desk-create" data-create-task href="/project/{pid}/stages?view_stage={stage}#task-create">'
              f'{icon("plus")} Добавить задачу</a>' if owner else '')
    if not tasks:
        return f'<div class="desk-empty">{icon("tasks")}<h2>Пока нет задач</h2>{create}</div>'
    rows = []
    statuses = {'done': 'Готово', 'progress': 'В работе', 'todo': 'К выполнению'}
    marks = {'done': 'check', 'progress': 'clock', 'todo': 'tasks'}
    for t in sorted(tasks, key=lambda t: (t['status'] == 'done', task_sort_key(t, 'deadline'))):
        n = t['stage_number']
        stage_title = f'Этап {n} · {NAMES[n-1]}' if n else 'Без этапа'
        status = t['status']
        due = deadline_info(t['deadline'], status, today)
        when = due['label'] if due['state'] in ('today', 'tomorrow') else due['display_date'] or due['label']
        name = escape(t['assignee_name'] or 'Без исполнителя')
        avatar = escape(initials(t['assignee_name'])) if t['assignee_name'] else icon('profile')
        urgent = '<em>Срочно</em>' if t['priority'] == 'urgent' and status != 'done' else ''
        rows.append(f'''<a class="desk-task" data-entry-stage="{n or 0}" data-state="{status}"
                data-assignee="{t['assignee_id'] or 0}" data-due="{due['state']}" data-mine="{int(t['assignee_id'] == user['id'])}"
                href="/project/{pid}?view_stage={n or stage}#task-{t['id']}">
            <div class="desk-subject"><strong>{escape(t['title'])}</strong><small>{stage_title}{urgent}</small></div>
            <span class="desk-assignee"><b aria-hidden="true">{avatar}</b><span>{name}</span></span>
            <span class="desk-date" title="{escape(deadline_text(due), quote=True)}">{icon("calendar")}{when}</span>
            <span class="desk-state">{icon(marks[status])}{statuses[status]}</span>{icon("arrow")}</a>''')
    filters = [('all', 'Все'), ('open', 'Открытые')]
    if user['role'] == 'student':
        filters.append(('mine', 'Мои'))
    filters += [('overdue', 'Просрочены'), ('done', 'Готово')]
    buttons = ''.join(f'<button type="button" data-task-filter="{key}" aria-pressed="{str(key == "all").lower()}">'
                      f'{label} <span></span></button>' for key, label in filters)
    return f'''<div class="desk-tasks">
      <div class="desk-title"><h2>Задачи команды</h2>{create}</div>
      <div class="desk-filters" hidden>
        <div role="group" aria-label="Фильтр задач">{buttons}</div>
        <label>{icon('search')}<input type="search" aria-label="Поиск по задаче или исполнителю" placeholder="Задача или исполнитель" maxlength="100"></label>
        <select data-stage-scope aria-label="Область поиска задач">
          <option value="all">Весь проект</option><option value="stage">Этап {stage} · {NAMES[selected]}</option>
        </select>
      </div>
      <button class="desk-person-filter" data-person-filter hidden type="button"><span></span>{icon("close")}</button>
      <div class="desk-task-list">
        <div class="desk-columns" aria-hidden="true"><span>Задача</span><span>Исполнитель</span><span>Срок</span><span>Статус</span></div>
        {''.join(rows)}
        <div class="desk-empty" data-scope-empty hidden>Подходящих задач нет.
          <button type="button" data-clear-tasks>Сбросить фильтры</button></div>
      </div>
      <div class="desk-task-footer"><span role="status" data-task-count></span>
        <a href="/project/{pid}#task-board">Доска задач {icon('arrow')}</a></div>
    </div>'''


def team_panel(pid, members):
    people = ''.join(f'<li><b aria-hidden="true">{escape(initials(m["username"]))}</b>'
                     f'<span>{escape(m["username"])}</span><small>{"Учитель" if m["role"] == "teacher" else "Ученик"}</small></li>'
                     for m in members[:5])
    return f'''<section class="studio-tool desk-members">
        <h2><a href="/project/{pid}/team">Команда <small>{len(members)}</small>{icon('arrow')}</a></h2>
        <ul>{people}</ul></section>'''


def desk_toolbar(pid, student, selected, initial_tab):
    tabs = [('result', 'document', 'Мой лист' if student else 'Результат'),
            ('tasks', 'tasks', 'Задачи'), ('history', 'history', 'История')]
    links = ''.join(f'<a href="?stage={selected+1}&amp;tab={key}" data-tab="{key}" '
                    f'aria-current="{"page" if key == initial_tab else "false"}">{icon(mark)}{label}</a>'
                    for key, mark, label in tabs)
    focus = (f'<button type="button" class="studio-focus" aria-pressed="false" aria-label="Режим фокуса" '
             f'title="Режим фокуса" hidden>{icon("overview")}<span>Режим фокуса</span></button>' if student else '')
    return f'''<div class="lw-viewbar"><nav class="lw-tabs" aria-label="Раздел проекта">{links}
        <a class="studio-library" href="/project/{pid}/materials">{icon("folder")}<span>Материалы</span></a></nav>
        <div class="lw-toolbar-actions">{focus}</div></div>'''


def event_links(pid, row):
    url = f'/project/{pid}/history?entry={row["id"]}#history-event-{row["id"]}'
    compare = (f'<a href="/project/{pid}/history/compare/{row["id"]}">Сравнить версии {icon("arrow")}</a>'
               if row['event'] == 'submit' and row['attempt'] > 1 else '')
    return f'<div class="studio-event-links"><a href="{url}">Открыть запись</a>{compare}</div>'


def revision_notes(pid, notes):
    if not notes:
        return ''
    items = []
    for note in notes:
        url = material_notes.link(pid, note['attachment_id'], note['page'], note['id'])
        items.append(f'<li><p>{escape(note["message"])}</p>'
                     f'<a href="{url}" target="_blank" rel="noopener">{escape(note["filename"])}'
                     f' · сдача №{note["attempt"]} {icon("external")}</a></li>')
    return '<aside class="studio-tool"><h2>Что исправить в файлах</h2><ul>' + ''.join(items) + '</ul></aside>'


def project_page(user, projects, project, stages, tasks, history, members, token, selected, criteria, files, notes, *, submitted=None, error="", unsaved="", upload_names=()):
    pid, name = project['id'], project['name']
    model = stage_model(stages)
    initial_tab = request.args.get('tab', 'result')
    if initial_tab not in ('result', 'tasks', 'history'):
        initial_tab = 'result'
    student = user['role'] == 'student'
    panels, properties = [], []
    today = business_today()
    has_teacher = any(member['role'] == 'teacher' for member in members)
    messages = ''.join(f'<p class="ln-saved" role="status">{escape(message)}</p>' for message in get_flashed_messages())
    for i, stage in enumerate(stages):
        number = i + 1
        status = model[i]['status']
        if status == 'locked':
            content = f'<p>Этап откроется после принятия этапа {i}.</p>'
        elif not student and status == 'review' and not error:
            review = center_url(work=f'stage-{pid}-{number}', detail=True)
            content = (f'<p class="stage-text">{escape(stage["result"])}</p>'
                       f'{presentation_link(stage["presentation_url"])}'
                       f'<a class="lw-button lw-button-primary" href="{review}">Проверить этап {icon("arrow")}</a>')
        elif user['role'] == 'teacher' and status in ('progress', 'returned'):
            content = '<p>Ученики ещё не сдали этап.</p>'
            if stage['teacher_comment']:
                content += f'<p class="stage-comment">Комментарий учителя: {escape(stage["teacher_comment"])}</p>'
        else:
            attachments = files.get(number, ()) if status in ('review', 'done') else ()
            content = render_stages(stages, user, token, submitted if i == selected else None,
                                    has_teacher, pid, only_number=number, compact=True, inline_editor=True,
                                    return_to=stage_editor_url(pid, number), criteria_by_stage=criteria,
                                    criterion_files=attachments, upload_names=upload_names if i == selected else ())
        if student and status == 'returned':
            content = revision_notes(pid, notes) + content
        if student and not has_teacher and status in ('progress', 'returned'):
            connect = (f' <a href="/supervision?project={pid}">Подключить учителя {icon("arrow")}</a>'
                       if project['owner_id'] == user['id'] else ' Попросите владельца подключить учителя.')
            content = f'<p class="studio-blocked">Для отправки нужен учитель.{connect}</p>' + content
        warning = f'<div role="alert">{escape(error)}{unsaved}</div>' if error and i == selected else ''
        prefix = f'<div class="studio-paper-meta" data-state="{status}"><span>Этап {number} из 5</span><span>{status_name(status)}</span></div>'
        instructions = (f'<details class="studio-guide"><summary>Что нужно сделать</summary>'
                        f'<p>{STAGE_DESCRIPTIONS[number]}</p></details>'
                        if student and status == 'returned' else f'<p>{STAGE_DESCRIPTIONS[number]}</p>')
        if status in ('review', 'done') or not student:
            instructions = ''
        panels.append(f'<article class="lw-result ln-stage-editor" data-stage-panel="{i}" {"hidden" if i != selected else ""}>{prefix}<h2>{escape(stage["title"])}</h2>{instructions}{warning}{content}</article>')
        stage_files = files.get(number, ()) if status != 'locked' else ()
        tools = (student_stage_tools(pid, number, tasks, stage_files, user['id'], today) if student
                 else teacher_stage_tools(pid, stage, status, stage_files))
        if tools:
            properties.append(f'<div data-stage-info="{i}" {"hidden" if i != selected else ""}>{tools}</div>')
    events = ''.join(f'<article class="ln-event" data-entry-stage="{row['number'] if row['kind'] == 'stage' else 0}"><span>{icon("history")}</span><div><strong>{escape(EVENTS.get(row["event"], "Обновление"))}</strong>'
                     f'<p>{event_context(row)} · {escape(row["actor_name"] or row["author_name"] or "Участник проекта")} · {format_timestamp(row["recorded_at"])}</p>'
                     f'{"<p>"+escape(row["comment"])+"</p>" if row["comment"] else ""}'
                     f'{event_links(pid, row)}</div></article>' for row in history)
    scope_control = ('<label class="studio-scope" hidden>Показать <select data-stage-scope>'
                     '<option value="all">Весь проект</option><option value="stage">Выбранный этап</option>'
                     '</select></label>')
    accepted = sum(s['state'] == 'done' for s in stages)
    heading = f'''<header class="studio-heading">
        <canvas class="flow-art" aria-hidden="true" data-accepted="{accepted}"></canvas>
        <div><h1>{escape(name)}</h1></div>
        <div class="studio-progress"><span>Принято этапов <b>{accepted} / 5</b></span>
        {''.join(f'<i class="{"complete" if step["state"] == "done" else ""}"></i>' for step in stages)}</div></header>'''
    return document(name, f'''<div class="lx-app-shell lw-shell project-studio {'student-studio' if student else 'teacher-studio'}">
      {sidebar(user, projects, pid, model, selected, initial_tab)}
      <main class="lx-app-main lw-view" id="linear-main">
        <header class="lx-app-topbar lw-topbar">
          <a href="/next">{icon('folder')} Проекты</a><span aria-hidden="true">/</span>
          <a class="lw-id" href="/project/{pid}" aria-label="Обзор проекта MFL-{pid:03}" title="{escape(name, quote=True)}">MFL-{pid:03}</a>
          <a class="desk-team-link" href="/project/{pid}/team">{icon('team')} Команда <b>{len(members)}</b></a>{theme_button()}
        </header>
        {heading}{desk_toolbar(pid, student, selected, initial_tab)}
        <div class="lw-body"><div class="lw-content">
        <section data-tab-panel="result" {"hidden" if initial_tab != "result" else ""}>{messages}{''.join(panels)}
          <details class="ln-orbit-overview"><summary>Обзор проекта · принято {accepted} из 5</summary>{orbit(model, selected, pid)}</details>
          <a class="lw-result-link" href="/project/{pid}/finish">Защита и результат {icon('arrow')}</a>
        </section>
        <section data-tab-panel="tasks" {"hidden" if initial_tab != "tasks" else ""}>{task_panel(pid, tasks, user, selected, student and project['owner_id'] == user['id'], today)}</section>
        <section data-tab-panel="history" {"hidden" if initial_tab != "history" else ""}>
          <div class="desk-title"><h2>Последние события</h2><a href="/project/{pid}/history">Вся история {icon('arrow')}</a></div>
          {scope_control if history else ''}<p data-scope-empty hidden>Нет недавних событий этапа.</p>
          {events or '<p class="lw-muted">Событий пока нет.</p>'}
        </section></div>
        <aside class="lw-inspector ln-inspector" aria-label="Инструменты этапа">{''.join(properties)}
          {team_panel(pid, members)}
        </aside></div></main></div>''')


def register_linear_views(app, *, login_required, current_user, get_db, projects_for_user,
                          project_details, tasks_for_project, members_for_project, token):
    @app.get('/next')
    @login_required
    def linear_home():
        user = current_user()
        query = request.args.get('q', '').strip()[:100]
        folded = query.casefold()
        rows_by_project = defaultdict(list)
        with closing(get_db()) as conn:
            projects = projects_for_user(connection=conn)
            matching = [p for p in projects if folded in p['name'].casefold() or folded == f'mfl-{p["id"]:03}']
            visible, page, pages = paginate_projects(matching, request.args.get('page', '1'))
            if visible:
                project_ids = tuple(p['id'] for p in visible)
                placeholders = ','.join('?' for _ in project_ids)
                for row in conn.execute(f"""SELECT s.project_id, s.number, s.state, s.reviewed_by
                    FROM project_stages s JOIN projects p ON p.id=s.project_id
                    WHERE p.id IN ({placeholders}) AND (p.owner_id=? OR EXISTS (
                        SELECT 1 FROM project_members m WHERE m.project_id=p.id AND m.user_id=?
                    ))""", (*project_ids, user['id'], user['id'])):
                    rows_by_project[row['project_id']].append(row)
        cards = []
        teacher = user['role'] == 'teacher'
        for p in visible:
            stages = stages_from_rows(rows_by_project[p['id']])
            accepted, current = stage_summary(stages)
            label = status_name(stage_status(current)) if current else 'Все этапы приняты'
            cards.append(f'<a class="ln-project-row" href="/next/project/{p["id"]}">{icon("folder")}<span>{escape(p["name"])}<small>MFL-{p["id"]:03} · {label}</small></span><span class="ln-progress">{accepted} / 5</span>{icon("arrow")}</a>')
        if projects:
            reset = '<a class="lw-button" href="/next">Сбросить</a>' if query else ''
            rows = f'<div class="ln-project-list">{"".join(cards)}</div>' if cards else '<p class="project-list-empty">Проекты не найдены.</p>'
            links = page_links('/next', page, page < pages, {'q': query} if query else None, page_total=pages)
            count = f'Найдено {len(matching)} из {len(projects)}' if query else f'Всего {len(projects)}'
            contents = f'''<form class="project-list-tools" method="get" action="/next" aria-label="Поиск проектов">
                <label>Поиск проектов<input name="q" type="search" maxlength="100"
                    placeholder="Название или код MFL" value="{escape(query, quote=True)}"></label>
                <div class="project-list-actions"><button type="submit">{icon('search')} Найти</button>{reset}</div>
                </form><p class="project-list-count">{count}</p>{rows}{links}'''
        elif teacher:
            contents = '<p class="lw-muted">Проекты появятся после назначения руководителем.</p>'
        else:
            contents = ('<p class="lw-muted">У вас пока нет проектов.</p>'
                        '<a class="lw-button lw-button-primary" href="/#project-create">Создать проект</a> '
                        '<a class="lw-button" href="/teams#team-invitations">Приглашения</a>')
        heading = 'Проекты учеников' if teacher else 'Мои проекты'
        action = ('<a class="lw-button" href="/teacher/review">Все проверки</a>' if teacher else
                  '<a class="lw-button lw-button-primary" href="/#project-create">Новый проект</a>' if projects else '')
        return document('Проекты', f'''<div class="lx-app-shell">{sidebar(user, projects)}
            <main class="lx-app-main" id="linear-main"><header class="lx-app-topbar">Обзор проектов{theme_button()}</header>
            <section class="ln-projects"><div class="ln-project-heading"><h1>{heading}</h1>{action}</div>{contents}</section>
            </main></div>''')

    @app.get('/next/project/<int:project_id>')
    @login_required
    def linear_project(project_id, *, submitted=None, error="", unsaved="", upload_names=()):
        user = current_user()
        with closing(get_db()) as conn:
            project = project_details(project_id, connection=conn) if 0 < project_id < 2**63 else None
            if project is None:
                return document('Нет доступа', f'<main class="ln-access" id="linear-main"><header class="lx-app-topbar"><a href="/next">К проектам</a>{theme_button()}</header><h1>Нет доступа к проекту</h1></main>'), 403
            stages = get_stages(conn, project_id)
            criteria = project_criteria.load(conn, project_id)
            last_submissions = conn.execute("""SELECT number, MAX(id) AS id FROM work_history
                WHERE project_id=? AND kind='stage' AND event='submit' GROUP BY number""", (project_id,)).fetchall()
            metadata = attachment_metadata(conn, [row['id'] for row in last_submissions])
            files = {row['number']: metadata.get(row['id'], ()) for row in last_submissions}
            _, current = stage_summary(stages)
            notes = ()
            if user['role'] == 'student' and current and stage_needs_revision(current):
                submission_id = next((row['id'] for row in last_submissions if row['number'] == current['number']), None)
                if submission_id:
                    notes = material_notes.open_stage_notes(conn, project_id, current['number'], submission_id)
            history = recent_history(conn, project_id)
            members = members_for_project(project_id, connection=conn)
            recent = projects_for_user(connection=conn, limit=SIDEBAR_PROJECTS)
            projects = [project, *(p for p in recent if p['id'] != project_id)][:SIDEBAR_PROJECTS]
            tasks = tasks_for_project(project_id, connection=conn)
        try:
            selected = int(request.args.get('stage', current['number'] if current else 5))-1
        except (ValueError, TypeError):
            selected = (current['number'] if current else 5)-1
        if error and current:
            selected = current['number'] - 1
        selected = max(0, min(4, selected))
        if current and selected >= current['number']:
            selected = current['number']-1
        return project_page(user, projects, project, stages, tasks, history, members, token(), selected, criteria, files, notes,
                            submitted=submitted, error=error, unsaved=unsaved, upload_names=upload_names)
