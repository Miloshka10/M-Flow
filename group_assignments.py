"""Class assignments reuse project submissions and require separate teacher consent."""
from collections import Counter
import class_analysis
import submission_analysis
from html import escape
import time
from urllib.parse import urlencode

from database import PostgresConnection, execute_schema_script, form_database_id, insert_id
from deadlines import business_today, deadline_info, format_timestamp, parse_deadline
from grading import MAX_SCORE, load_scores, summarize
from interface import icon
from learning_groups import VIEWS, _lock, group_for
from material_links import safe_web_url
from navigation import bounded_page, page_links, project_step_url
from project_rules import create_owned_project, has_project_teacher
from project_stages import get_stages, stage_summary, stages_from_rows
from project_workspace import next_step
from teacher_supervision import consented_connection
from teamwork import hidden_token
from video_defense import defense_for

PAGE_SIZE = 12
HOME_ASSIGNMENTS_LIMIT = 4
ROSTER_SIZE = 30
PROGRESS = {
    'not_started': 'Не начал', 'awaiting_teacher': 'Нужно согласовать сопровождение',
    'working': 'В работе', 'review': 'Ждёт проверки', 'returned': 'На доработке',
    'accepted': 'Этапы и защита приняты',
}
RESULTS = {'results': 'Все итоги', 'to_grade': 'К оцениванию', 'published': 'Оценка опубликована'}
VALID_LINKS = """SELECT a.group_id,ap.assignment_id,ap.student_id,p.id AS project_id
    FROM group_assignment_projects ap JOIN group_assignments a ON a.id=ap.assignment_id
    JOIN learning_group_members m ON m.group_id=a.group_id AND m.student_id=ap.student_id
    JOIN projects p ON p.id=ap.project_id AND p.owner_id=m.student_id"""


def initialize_assignments(conn):
    execute_schema_script(conn, """
        CREATE TABLE IF NOT EXISTS group_assignments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            group_id INTEGER NOT NULL REFERENCES learning_groups(id),
            title TEXT NOT NULL,
            goal TEXT NOT NULL,
            due_on TEXT NOT NULL,
            materials TEXT NOT NULL DEFAULT '',
            material_url TEXT NOT NULL DEFAULT '',
            revision INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (CAST(CURRENT_TIMESTAMP AS TEXT))
        );
        CREATE INDEX IF NOT EXISTS idx_group_assignments_group ON group_assignments(group_id,id);
        CREATE TABLE IF NOT EXISTS group_assignment_projects (
            assignment_id INTEGER NOT NULL REFERENCES group_assignments(id),
            student_id INTEGER NOT NULL REFERENCES users(id),
            project_id INTEGER NOT NULL UNIQUE REFERENCES projects(id),
            linked_at TEXT NOT NULL DEFAULT (CAST(CURRENT_TIMESTAMP AS TEXT)),
            PRIMARY KEY (assignment_id,student_id)
        );
    """)


def assignments_for(conn, group_id, limit, offset=0):
    return conn.execute("""SELECT id,title,due_on FROM group_assignments
        WHERE group_id=? ORDER BY id DESC LIMIT ? OFFSET ?""", (group_id, limit, offset)).fetchall()


def student_assignments(conn, student_id, limit, offset=0):
    return conn.execute(f"""WITH linked AS ({VALID_LINKS}), team AS (
        SELECT l.assignment_id,MIN(l.project_id) AS project_id FROM linked l
        JOIN project_members pm ON pm.project_id=l.project_id AND pm.user_id=?
        GROUP BY l.assignment_id HAVING COUNT(*)=1
    )
        SELECT a.id,a.group_id,a.title,a.due_on,g.name AS group_name,
            COALESCE(own.project_id,team.project_id) AS project_id
        FROM learning_group_members m
        JOIN learning_groups g ON g.id=m.group_id AND g.archived=0
        JOIN group_assignments a ON a.group_id=g.id
        LEFT JOIN linked own ON own.assignment_id=a.id AND own.student_id=m.student_id
        LEFT JOIN team ON team.assignment_id=a.id
        WHERE m.student_id=?
        ORDER BY CASE WHEN COALESCE(own.project_id,team.project_id) IS NULL THEN 0 ELSE 1 END,a.due_on,a.id
        LIMIT ? OFFSET ?""", (student_id, student_id, limit, offset)).fetchall()


def student_assignment_cards(rows):
    cards = []
    for row in rows:
        due = deadline_info(row['due_on'])['display_date']
        assignment_url = f'/groups/{row["group_id"]}/assignments/{row["id"]}'
        state = 'Проект связан' if row['project_id'] else 'Нужно выбрать или создать проект'
        cards.append(f'''<li><a href="{assignment_url}">
            <span><strong>{escape(row["title"])}</strong><small>{escape(row["group_name"])} · {state}</small></span>
            <span class="due-label">Срок {escape(due)}</span></a></li>''')
    return f'<ul class="upcoming-list">{"".join(cards)}</ul>' if cards else '<p>В действующих группах пока нет заданий.</p>'


def assignment_for(conn, group_id, assignment_id):
    assignment = conn.execute('SELECT * FROM group_assignments WHERE group_id=? AND id=?',
                              (group_id, assignment_id)).fetchone()
    if assignment is None:
        raise PermissionError('Задание недоступно в этой группе.')
    return assignment


def classroom_context(conn, user, args):
    """Resolve an optional class context independently of project permissions."""
    raw_group, raw_assignment = args.get('group'), args.get('assignment')
    if raw_group is None and raw_assignment is None:
        return {}
    group_id = form_database_id(raw_group)
    group = group_for(conn, user, group_id, teacher_only=True)
    assignment = assignment_for(conn, group_id, form_database_id(raw_assignment)) if raw_assignment is not None else None
    params = {'group': group_id}
    if assignment:
        params['assignment'] = assignment['id']
        view = args.get('class_view', 'all')
        if view in PROGRESS or view in RESULTS:
            params['class_view'] = view
        page = bounded_page(args.get('class_page', '1'))
        if page > 1:
            params['class_page'] = page
    elif args.get('roster') == '1':
        params['roster'] = 1
        view = args.get('class_view', 'all')
        if view in VIEWS:
            params['class_view'] = view
        params['class_page'] = bounded_page(args.get('class_page', '1'))
        params['class_q'] = args.get('class_q', '').strip()[:100]
    return dict(group=group, assignment=assignment, params=params)


def classroom_return_url(context):
    group_id = context['group']['id']
    assignment = context['assignment']
    params = context['params']
    if not assignment:
        if params.get('roster'):
            query = urlencode({key: params['class_' + key] for key in ('view', 'page', 'q')
                               if params.get('class_' + key)})
            return f'/groups/{group_id}?{query}#class-roster'
        return f'/groups/{group_id}'
    query = urlencode({key: params['class_' + key] for key in ('view', 'page') if 'class_' + key in params})
    return f'/groups/{group_id}/assignments/{assignment["id"]}' + (f'?{query}' if query else '') + '#class-progress'


def cabinet_groups(conn, teacher_id, projects, limit=3):
    """Count only independently visible work, even when a class also has private projects."""
    accessible = {p['id']: p for p in projects}
    groups = {}
    # Reuse the same ownership checks as classroom_project_scope. One project
    # linked to two assignments, or also on the roster, counts only once per class.
    rows = conn.execute(f"""WITH recent AS (
            SELECT id,name FROM learning_groups WHERE teacher_id=? AND archived=0
            ORDER BY id DESC LIMIT ?
        ), links AS (
            SELECT a.group_id,a.project_id FROM ({VALID_LINKS}) a JOIN recent c ON c.id=a.group_id
            UNION SELECT m.group_id,p.id FROM learning_group_members m JOIN recent c ON c.id=m.group_id
                JOIN projects p ON p.id=m.project_id AND p.owner_id=m.student_id
        ), sizes AS (
            SELECT m.group_id,COUNT(*) AS members FROM learning_group_members m
                JOIN recent c ON c.id=m.group_id GROUP BY m.group_id
        )
        SELECT c.id,c.name,COALESCE(s.members,0) AS members,l.project_id
        FROM recent c LEFT JOIN sizes s ON s.group_id=c.id LEFT JOIN links l ON l.group_id=c.id
        ORDER BY c.id DESC""", (teacher_id, limit))
    for row in rows:
        group = groups.setdefault(row['id'], dict(id=row['id'], name=row['name'], members=row['members'],
                                                   pending=0, returned=0, overdue=0))
        project = accessible.get(row['project_id'])
        if project:
            group['pending'] += project['pending_count']
            group['returned'] += project['needs_revision']
            group['overdue'] += project['counts']['overdue']
    return list(groups.values())


def classroom_project_scope(context):
    group_id = context['group']['id']
    assignment = context['assignment']
    linked = f'SELECT project_id AS id FROM ({VALID_LINKS}) links WHERE group_id=?'
    if assignment:
        return linked + ' AND assignment_id=?', (group_id, assignment['id'])
    return (linked + """ UNION SELECT p.id FROM learning_group_members m
        JOIN projects p ON p.id=m.project_id AND p.owner_id=m.student_id WHERE m.group_id=?""", (group_id, group_id))


def project_in_classroom(conn, context, project_id):
    query, params = classroom_project_scope(context)
    return conn.execute(f'SELECT 1 FROM ({query}) projects_in_class WHERE id=?', (*params, project_id)).fetchone() is not None


def assignment_fields(form):
    fields = tuple(form.get(key, '').strip() for key in ('title', 'goal', 'due_on', 'materials', 'material_url'))
    title, goal, due_on, materials, url = fields
    if not title or len(title) > 120 or not goal or len(goal) > 2000:
        raise ValueError('Укажите название до 120 символов и цель до 2000 символов.')
    if parse_deadline(due_on) is None:
        raise ValueError('Укажите корректную дату сдачи.')
    if len(materials) > 2000 or (url and not safe_web_url(url)):
        raise ValueError('Материалы должны быть до 2000 символов. Используйте ссылку HTTP или HTTPS.')
    return fields


def save_assignment(conn, user, group_id, form, assignment_id=None):
    _lock(conn, group_id=group_id)
    group = group_for(conn, user, group_id, teacher_only=True)
    if group['archived']:
        raise ValueError('Для изменения заданий восстановите группу из архива.')
    fields = assignment_fields(form)
    if assignment_id is None:
        assignment_id = insert_id(conn, """INSERT INTO group_assignments
            (group_id,title,goal,due_on,materials,material_url) VALUES (?,?,?,?,?,?)""", (group_id, *fields))
    else:
        assignment = assignment_for(conn, group_id, assignment_id)
        if form.get('revision') != str(assignment['revision']):
            raise ValueError('Задание изменилось. Откройте свежую версию и повторите правку.')
        conn.execute("""UPDATE group_assignments SET title=?,goal=?,due_on=?,materials=?,material_url=?,
            revision=revision+1 WHERE group_id=? AND id=?""", (*fields, group_id, assignment_id))
    conn.commit()
    return assignment_id


def link_project(conn, user, group_id, assignment_id, form):
    _lock(conn, group_id=group_id)
    group = group_for(conn, user, group_id)
    if user['role'] != 'student' or group['archived']:
        raise PermissionError('Начать проект может ученик действующей группы.')
    assignment_for(conn, group_id, assignment_id)
    action = form.get('action')
    existing = conn.execute("""SELECT project_id FROM group_assignment_projects
        WHERE assignment_id=? AND student_id=?""", (assignment_id, user['id'])).fetchone()
    if action == 'create_project' and not existing:
        project_id = create_owned_project(conn, user['id'], form.get('project_name', ''))
    elif action == 'link_project' and not existing:
        project_id = form_database_id(form.get('project_id'))
    elif action == 'propose' and existing:
        project_id = existing['project_id']
    else:
        raise ValueError('Обновите страницу. Задание уже связано с проектом или действие недоступно.')
    if isinstance(conn, PostgresConnection):
        conn.execute('SELECT id FROM projects WHERE id=? FOR UPDATE', (project_id,))
    if not conn.execute('SELECT 1 FROM projects WHERE id=? AND owner_id=?', (project_id, user['id'])).fetchone():
        raise PermissionError('Для задания можно выбрать только свой проект.')
    if action == 'propose':
        consented_connection(conn, user, project_id, group['teacher_id'])
    else:
        if conn.execute('SELECT 1 FROM group_assignment_projects WHERE project_id=?', (project_id,)).fetchone():
            raise ValueError('Этот проект уже связан с другим заданием.')
        conn.execute("""INSERT INTO group_assignment_projects(assignment_id,student_id,project_id)
            VALUES(?,?,?)""", (assignment_id, user['id'], project_id))
    conn.commit()
    return project_id


def progress_rows(conn, group, assignment, user):
    teacher = user['role'] == 'teacher'
    # Roster names and linked project titles are visible to the group teacher.
    # Submission metadata is loaded only for projects the viewer can open.
    rows = [dict(row) for row in conn.execute(f"""WITH linked AS ({VALID_LINKS} WHERE ap.assignment_id=?), team AS (
        SELECT pm.user_id,MIN(l.project_id) AS project_id FROM linked l
        JOIN project_members pm ON pm.project_id=l.project_id
        GROUP BY pm.user_id HAVING COUNT(*)=1
    )
        SELECT m.student_id,u.username,p.id AS project_id,p.name AS project_name,p.owner_id,
            CASE WHEN p.id IS NOT NULL AND EXISTS (SELECT 1 FROM project_members pm
                WHERE pm.project_id=p.id AND pm.user_id=?) THEN 1 ELSE 0 END AS connected
        FROM learning_group_members m JOIN users u ON u.id=m.student_id AND u.role='student'
        LEFT JOIN linked own ON own.student_id=m.student_id
        LEFT JOIN team ON team.user_id=m.student_id
        LEFT JOIN projects p ON p.id=COALESCE(own.project_id,team.project_id)
        WHERE m.group_id=? AND (?=1 OR m.student_id=?) ORDER BY u.username,u.id""",
        (assignment['id'], group['teacher_id'], group['id'], int(teacher), user['id']))]
    ids = sorted({row['project_id'] for row in rows if row['project_id'] and (not teacher or row['connected'])})
    stages, defenses, first, grades, requests = {}, {}, {}, {}, {}
    if ids:
        marks = ','.join('?' for _ in ids)
        for stage in conn.execute(f"""SELECT project_id,number,state,reviewed_by
            FROM project_stages WHERE project_id IN ({marks}) ORDER BY number""", ids):
            stages.setdefault(stage['project_id'], []).append(stage)
        defenses = {r['project_id']: r['state'] for r in conn.execute(
            f'SELECT project_id,state FROM project_defenses WHERE project_id IN ({marks})', ids)}
        first = {r['project_id']: r['first_at'] for r in conn.execute(f"""SELECT project_id,MIN(recorded_at) AS first_at
            FROM work_history WHERE project_id IN ({marks}) AND kind='stage' AND event='submit' GROUP BY project_id""", ids)}
        if teacher:
            grades = {(r['project_id'], r['student_id']): r for r in conn.execute(f"""
                SELECT project_id,student_id,scores_json,state FROM project_assessments
                WHERE project_id IN ({marks}) AND teacher_id=?""", (*ids, user['id']))}
    unconnected = sorted({row['project_id'] for row in rows if row['project_id'] and not row['connected']})
    if teacher and unconnected:
        marks = ','.join('?' for _ in unconnected)
        requests = {r['project_id']: r['request_id'] for r in conn.execute(f"""
            SELECT r.project_id,MAX(r.id) AS request_id FROM supervision_requests r
            JOIN projects p ON p.id=r.project_id AND p.owner_id=r.owner_id
            WHERE r.project_id IN ({marks}) AND r.target_id=? AND r.owner_approved=1
            AND r.state='pending' AND r.expires>? GROUP BY r.project_id""", (*unconnected, user['id'], int(time.time())))}
    for row in rows:
        pid = row['project_id']
        _, current = stage_summary(stages_from_rows(stages.get(pid, ())))
        current = current or {}
        defense = defenses.get(pid)
        row['status'] = (
            'not_started' if not pid else
            'awaiting_teacher' if teacher and not row['connected'] else
            'review' if current.get('state') == 'review' or defense == 'submitted' else
            'returned' if (current.get('state') == 'progress' and current['reviewed_by']) or defense == 'returned' else
            'accepted' if not current and defense == 'accepted' else
            'working'
        )
        row['work'] = (f'stage-{pid}-{current["number"]}' if current.get('state') == 'review' else
                       f'defense-{pid}' if defense == 'submitted' else '')
        row['first_at'] = first.get(pid)
        row['assessment'] = grades.get((pid, row['student_id']))
        row['request_id'] = requests.get(pid)
    return rows


def assessment_state(row):
    grade = row['assessment']
    if grade is not None and grade['state'] == 'published':
        return 'published'
    return 'to_grade' if row['status'] == 'accepted' else ''


def assignment_cards(group_id, assignments):
    cards = []
    for assignment in assignments:
        due = deadline_info(assignment['due_on'])['display_date']
        cards.append(f'<li><a href="/groups/{group_id}/assignments/{assignment["id"]}">{escape(assignment["title"])}</a> · срок {escape(due)}</li>')
    return '<ul>' + ''.join(cards) + '</ul>' if cards else '<p>Заданий пока нет.</p>'


def group_assignment_section(conn, group):
    gid = group['id']
    return (f'<section class="group-panel"><h2>Задания группы</h2>{assignment_cards(gid, assignments_for(conn, gid, 3))}'
            f'<a href="/groups/{gid}/assignments">Открыть задания группы {icon("arrow")}</a></section>')


def classroom_overview(conn, group, *, empty=False):
    gid = group['id']
    base = f'/groups/{gid}/assignments'
    issue = f'<a class="btn" href="{base}?create=1#new-assignment">{icon("plus")} Выдать задание</a>' if not group['archived'] else ''
    if empty and not group['archived']:
        existing = assignments_for(conn, gid, 3)
        return (f'<section class="group-panel"><h2>Задания группы</h2>'
                + (assignment_cards(gid, existing) if existing else '')
                + f'<nav class="group-actions class-desk">{issue}<a href="{base}">Открыть задания группы</a></nav></section>')
    review = f'/teacher/review?group={gid}'
    upcoming = conn.execute("""SELECT id,title,due_on FROM group_assignments
        WHERE group_id=? AND due_on>=? ORDER BY due_on,id LIMIT 3""", (gid, business_today().isoformat())).fetchall()
    class_query, class_params = classroom_project_scope({'group': group, 'assignment': None})
    pending = conn.execute(f"""WITH class_projects AS ({class_query}), visible AS (
        SELECT c.id FROM class_projects c JOIN project_members pm ON pm.project_id=c.id
        WHERE pm.user_id=?
    )
    SELECT (SELECT COUNT(*) FROM project_stages s JOIN visible v ON v.id=s.project_id
        WHERE s.state='review' AND s.number-1=(SELECT COUNT(*) FROM project_stages prior
            WHERE prior.project_id=s.project_id AND prior.number<s.number AND prior.state='done'))
        + (SELECT COUNT(*) FROM project_defenses d JOIN visible v ON v.id=d.project_id WHERE d.state='submitted') AS total""",
        (*class_params, group['teacher_id'])).fetchone()['total']
    deadlines = assignment_cards(gid, upcoming) if upcoming else '<p>Ближайших сроков нет.</p>'
    highlighted = upcoming[:1] or assignments_for(conn, gid, 1)
    snapshot = ''
    if highlighted:
        assignment = highlighted[0]
        target = f'{base}/{assignment["id"]}'
        rows = progress_rows(conn, group, assignment, {'role': 'teacher', 'id': group['teacher_id']})
        counts = Counter(assessment_state(row) for row in rows)
        without_project = sum(row['status'] == 'not_started' for row in rows)
        snapshot = f'''<h3><a href="{target}">{escape(assignment["title"])}</a></h3>
            <nav class="group-actions" aria-label="Состояние задания">
            <a href="{target}?view=not_started#class-progress">Без проекта: {without_project}</a>
            <a href="{target}?view=to_grade#class-progress">К оцениванию: {counts["to_grade"]}</a>
            <a href="{target}?view=published#class-progress">Оценки опубликованы: {counts["published"]}</a></nav>'''
    return f'''<section class="group-panel" aria-labelledby="classroom-overview"><h2 id="classroom-overview">Обзор класса</h2>
        <nav class="group-actions class-desk" aria-label="Рабочее место класса">{issue}
            <a href="{base}">Открыть задания группы</a>
            <a href="{review}">На проверке: {pending}</a>
            <a href="{base}?mode=results">Результаты по заданиям</a>
            <a href="#class-roster">Состав класса</a></nav>
        {snapshot}<h3>Ближайшие сроки</h3>{deadlines}</section>'''


def assignment_form(token, values, editing=False):
    def value(field):
        return escape(str(values.get(field, '')), quote=True)
    return f'''<form method="post" class="group-form">{hidden_token(token)}
        <input type="hidden" name="action" value="save">
        <input type="hidden" name="revision" value="{value("revision")}">
        <label>Название задания<input name="title" maxlength="120" required value="{value("title")}"></label>
        <label>Цель<textarea name="goal" maxlength="2000" rows="4" required>{value("goal")}</textarea></label>
        <label>Срок сдачи<input type="date" name="due_on" required value="{value("due_on")}"></label>
        <label>Материалы и инструкции<textarea name="materials" rows="3" maxlength="2000">{value("materials")}</textarea></label>
        <label>Ссылка на материалы<input type="url" name="material_url" maxlength="2000" value="{value("material_url")}"></label>
        <button data-ui-icon="save">{"Сохранить задание" if editing else "Выдать задание"}</button></form>'''


STYLES = '<link rel="stylesheet" href="/static/learning-groups.css?v=20261210-class-filters">'


def render_assignments(conn, user, group, token, page, submitted=None, *, results=False, create=False):
    base = f'/groups/{group["id"]}/assignments'
    rows = assignments_for(conn, group['id'], PAGE_SIZE + 1, (page - 1) * PAGE_SIZE)
    if results:
        links = ''.join(f'<li><a href="{base}/{row["id"]}?view=results#class-progress">{escape(row["title"])}</a></li>'
                        for row in rows[:PAGE_SIZE])
        return (STYLES + '<section class="group-panel"><h2>Выберите задание</h2>'
                + (f'<ul>{links}</ul>' if links else '<p>Заданий пока нет.</p>')
                + page_links(base, page, len(rows) > PAGE_SIZE, {'mode': 'results'}) + '</section>')
    body = STYLES + f'<section class="group-panel">{assignment_cards(group["id"], rows[:PAGE_SIZE])}'
    body += page_links(base, page, len(rows) > PAGE_SIZE) + '</section>'
    if user['role'] == 'teacher' and not group['archived']:
        opened = ' open' if create or submitted is not None or not rows else ''
        body += (f'<details class="group-panel" id="new-assignment"{opened}><summary>Новое задание</summary>'
                 + assignment_form(token, submitted or {}) + '</details>')
    return body


def student_assignment(conn, user, group, assignment, row, token):
    if row and row['project_id']:
        pid = row['project_id']
        base = f'/project/{pid}'
        active_teacher = has_project_teacher(conn, pid)
        published = conn.execute("""SELECT 1 FROM project_assessments
            WHERE project_id=? AND student_id=? AND state='published' LIMIT 1""", (pid, user['id'])).fetchone() is not None
        step = next_step(get_stages(conn, pid), 'student', True, active_teacher, defense_for(conn, pid), published)
        target = project_step_url(pid, step) or base
        pending = conn.execute("""SELECT 1 FROM supervision_requests WHERE project_id=? AND owner_id=?
            AND target_id=? AND state='pending' AND expires>?""",
            (pid, user['id'], group['teacher_id'], int(time.time()))).fetchone()
        proposal = ''
        if row['owner_id'] == user['id'] and not row['connected'] and not group['archived']:
            proposal = (f'<form method="post">{hidden_token(token)}<button name="action" value="propose">Предложить сопровождение учителю группы</button></form>'
                        if not pending else '<p>Запрос отправлен. <a href="/supervision">Открыть согласования</a>.</p>')
        next_link = f'<a href="{escape(target, quote=True)}">{escape(step["action"] or "Открыть проект")}</a>'
        if step['key'] == 'teacher-missing' and proposal:
            step.update(title='Согласуй сопровождение проекта',
                        text='После подтверждения учителем можно отправить работу на проверку.')
            next_link = ''
        return f'''<section class="group-panel"><h2>Следующий шаг</h2><h3>{escape(step["title"])}</h3>
            <p>{escape(step["text"])}</p><div class="group-actions">{next_link}
            <a href="{base}">Обзор проекта</a>{proposal}</div></section>'''
    if group['archived']:
        return '<p>Группа в архиве. Начать проект по заданию уже нельзя.</p>'
    projects = conn.execute("""SELECT p.id,p.name FROM projects p WHERE p.owner_id=? AND NOT EXISTS
        (SELECT 1 FROM group_assignment_projects ap WHERE ap.project_id=p.id) ORDER BY p.id DESC""", (user['id'],)).fetchall()
    options = ''.join(f'<option value="{p["id"]}">{escape(p["name"])}</option>' for p in projects)
    link = f'''<form method="post" class="group-form">{hidden_token(token)}
        <label>Готовый проект<select name="project_id" required><option value="">Выберите проект</option>{options}</select></label>
        <button name="action" value="link_project">Привязать проект</button></form>''' if options else ''
    return f'''<section class="group-panel"><h2>Начать работу</h2><form method="post" class="group-form">{hidden_token(token)}
        <label>Название проекта<input name="project_name" value="{escape(assignment["title"][:80], quote=True)}" required maxlength="80"></label>
        <button name="action" value="create_project">Создать проект по заданию</button></form>{link}
        <p>Учитель увидит название проекта. Доступ к работам появится после согласования сопровождения.</p></section>'''


def teacher_progress(group, assignment, rows, view, page, analysis_rows, token, model):
    counts = Counter(row['status'] for row in rows)
    base = f'/groups/{group["id"]}/assignments/{assignment["id"]}'
    published = [row for row in rows if assessment_state(row) == 'published']
    to_grade = [row for row in rows if assessment_state(row) == 'to_grade']
    results = {'results': published + to_grade, 'to_grade': to_grade, 'published': published}
    scope = {'group': group['id'], 'assignment': assignment['id'], 'class_view': view, 'class_page': page}
    review_url = escape('/teacher/review?' + urlencode(scope), quote=True)

    def filter_link(key, label, count):
        current = ' aria-current="page"' if key == view else ''
        href = base + '#class-progress' if key == 'all' else f'{base}?view={key}#class-progress'
        return f'<a href="{href}"{current}>{label}: {count}</a>'

    progress_options = [('all', 'Все', len(rows))]
    progress_options.extend((key, label, counts[key]) for key, label in PROGRESS.items())
    result_options = [(key, label, len(results[key])) for key, label in RESULTS.items()]
    groups = ''.join(filter_link(*option) for option in progress_options)
    result_filters = ''.join(filter_link(*option) for option in result_options)

    def select_options(options):
        return ''.join(f'<option value="{key}"{" selected" if key == view else ""}>{label}: {count}</option>'
                       for key, label, count in options)

    mobile_filter = f'''<form class="class-compact-filter" method="get" action="{base}#class-progress">
        <label>Показать<select name="view"><optgroup label="Статус работы">{select_options(progress_options)}</optgroup>
        <optgroup label="Личные оценки">{select_options(result_options)}</optgroup></select></label>
        <button type="submit">Применить</button></form>'''
    filtered = results[view] if view in results else [row for row in rows if view == 'all' or row['status'] == view]
    start = (page - 1) * ROSTER_SIZE
    students = []
    selectable = False
    has_status = False
    review_count = len({row['work'] for row in rows if row['work']})
    for row in filtered[start:start + ROSTER_SIZE]:
        name = escape(row['project_name'] or 'Проект не выбран')
        grade_label = '—'
        actions = []
        if row['connected']:
            pid = row['project_id']
            name = f'<a href="/project/{pid}">{name}</a>'
            grade = row['assessment']
            if row['work']:
                actions.append(f'<a href="{review_url}&amp;work={row["work"]}#review-detail">Открыть сдачу</a>')
                job = analysis_rows.get(row['work'])
                if job:
                    state = job['state']
                    if state:
                        has_status = True
                        actions.append(f'<span>{class_analysis.LABELS[state]}</span>')
                    if model and state in (None, 'failed', 'stale', 'interrupted', 'cancelled'):
                        selectable = True
                        actions.append(f'<label><input form="class-analysis" type="checkbox" name="history_id" '
                                       f'value="{job["history_id"]}"> Разобрать · {escape(row["username"])}</label>')
            if grade and grade['state'] == 'published':
                total, mark = summarize(load_scores(grade))
                grade_label = f'Опубликована · {total} / {MAX_SCORE}' + (f' · оценка {mark}' if mark is not None else '')
            elif grade:
                grade_label = 'Черновик'
            elif row['status'] == 'accepted':
                grade_label = 'Готово к оцениванию'
            if grade or row['status'] == 'accepted':
                target = escape(f'/project/{pid}/assessment?' + urlencode({'student_id': row['student_id'], **scope}), quote=True)
                label = 'Открыть оценку' if grade else 'Выставить оценку'
                actions.append(f'<a href="{target}">{label}</a>')
        if row['request_id']:
            actions.append(f'<a href="/supervision#request-{row["request_id"]}">Рассмотреть сопровождение</a>')
        first = f'<br><small>Первая сдача: {escape(format_timestamp(row["first_at"]))}</small>' if row['first_at'] else ''
        cells = (escape(row['username']), name, PROGRESS[row['status']] + first, grade_label,
                 '<br>'.join(actions) or '—')
        students.append(cells)
    columns = ('Ученик', 'Проект', 'Ход работы', 'Моя оценка', 'Действия')
    header = ''.join(f'<th scope="col">{label}</th>' for label in columns)
    roster = ''.join('<tr>' + ''.join(f'<td data-label="{label}"><div class="group-cell">{value}</div></td>' for label, value in zip(columns, cells))
                     + '</tr>' for cells in students)
    table = (f'<div class="group-table-wrap"><table class="group-table"><thead><tr>{header}</tr></thead><tbody>{roster}'
             '</tbody></table></div>') if roster else '<p>По этому фильтру пока нет результатов.</p>'
    if selectable or has_status:
        refresh = f'<a href="{base}?view={view}&amp;page={page}#class-progress">Обновить статусы</a>'
        submit = ('<button name="action" value="queue_analysis">Разобрать выбранные сдачи</button>'
                  if selectable else '')
        limit = ('Groq · GPT-OSS 120B · до 5 сдач одновременно' if model == submission_analysis.CLOUD_MODEL
                 else 'Локальная модель · до 30 сдач за запуск')
        details = f'<p>{limit}</p>{class_analysis.consent_field(model)}' if selectable else ''
        table += f'<form method="post" id="class-analysis">{hidden_token(token)}{details}{submit} {refresh}</form>'
    elif not model and any(row['work'] in analysis_rows for row in rows):
        table += '<p>ИИ не настроен. Откройте сдачу для ручной проверки.</p>'
    return (f'<section class="group-panel" id="class-progress"><h2>Прогресс класса</h2>'
            f'<a class="action-link" href="{review_url}">Очередь задания: {review_count}</a>'
            f'<nav class="group-actions class-progress-links" aria-label="Статус работы">{groups}</nav>'
            f'<nav class="group-actions class-progress-links" aria-label="Личные оценки">{result_filters}</nav>{mobile_filter}{table}'
            + page_links(base, page, len(filtered) > start + ROSTER_SIZE, {'view': view}, '#class-progress') + '</section>')


def render_assignment(conn, user, group, assignment, token, args, submitted=None):
    rows = progress_rows(conn, group, assignment, user)
    due = deadline_info(assignment['due_on'])
    body = STYLES + f'''<section class="group-panel"><h2>Цель</h2><p class="group-text">{escape(assignment["goal"])}</p>
        <p>Срок сдачи · {escape(due["display_date"])} (МСК)</p>'''
    if assignment['materials'] or assignment['material_url']:
        body += f'<h2>Материалы</h2><p class="group-text">{escape(assignment["materials"])}</p>'
        if safe_web_url(assignment['material_url']):
            body += f'<a href="{escape(assignment["material_url"], quote=True)}" rel="noopener noreferrer" target="_blank">Открыть материалы</a>'
    body += '</section>'
    if user['role'] == 'student':
        return body + student_assignment(conn, user, group, assignment, rows[0] if rows else None, token)
    view = args.get('view', 'all')
    view = view if view in PROGRESS or view in RESULTS else 'all'
    jobs = class_analysis.available(conn, assignment['id'], user['id'])
    jobs_by_work = {f'stage-{pid}-{number}': job for (pid, number), job in jobs.items()}
    body += teacher_progress(group, assignment, rows, view, bounded_page(args.get('page', '1')),
                             jobs_by_work, token, submission_analysis.review_model())
    if not group['archived']:
        opened = ' open' if submitted is not None else ''
        body += (f'<details class="group-panel"{opened}><summary>Изменить задание</summary>'
                 + assignment_form(token, dict(assignment) if submitted is None else submitted, editing=True) + '</details>')
    return body
