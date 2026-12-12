"""Профили навыков и добровольные межклассные команды проектов."""

import json
from collections import defaultdict
from deadlines import business_today, deadline_info, task_sort_key
from interface import icon
from html import escape
from design_suite import initials
from database import execute_schema_script, begin_project_write, begin_invitation_write, form_database_id


def initialize_teamwork(conn):
    execute_schema_script(conn, """
        CREATE TABLE IF NOT EXISTS student_profiles (
            user_id INTEGER PRIMARY KEY REFERENCES users(id),
            class_name TEXT NOT NULL DEFAULT '',
            direction TEXT NOT NULL DEFAULT '',
            skills_json TEXT NOT NULL DEFAULT '[]',
            bio TEXT NOT NULL DEFAULT '',
            discoverable INTEGER NOT NULL DEFAULT 0 CHECK(discoverable IN (0,1))
        );
        CREATE TABLE IF NOT EXISTS team_invitations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL REFERENCES projects(id),
            sender_id INTEGER NOT NULL REFERENCES users(id),
            invitee_id INTEGER NOT NULL REFERENCES users(id),
            role_text TEXT NOT NULL DEFAULT '',
            message TEXT NOT NULL DEFAULT '',
            state TEXT NOT NULL CHECK(state IN ('pending','accepted','declined','cancelled')),
            updated_at TEXT NOT NULL DEFAULT (CAST(CURRENT_TIMESTAMP AS TEXT)),
            UNIQUE(project_id, invitee_id)
        );
        CREATE INDEX IF NOT EXISTS idx_invitations_recipient ON team_invitations(invitee_id,state);
        CREATE TABLE IF NOT EXISTS team_member_roles (
            project_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            role_text TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(project_id,user_id),
            FOREIGN KEY(project_id,user_id) REFERENCES project_members(project_id,user_id) ON DELETE CASCADE
        );
    """)


def profile_for(conn, user_id):
    row = conn.execute("SELECT * FROM student_profiles WHERE user_id=?", (user_id,)).fetchone()
    return dict(row) if row else dict(user_id=user_id, class_name="", direction="", skills_json="[]", bio="", discoverable=0)


def save_profile(conn, user_id, form):
    class_name, direction, bio = (form.get(key, "").strip() for key in ("class_name", "direction", "bio"))
    if len(class_name) > 30 or len(direction) > 60 or len(bio) > 500:
        raise ValueError("Класс — до 30 символов, направление — до 60, описание — до 500.")
    raw = form.get("skills", "")
    if len(raw) > 600:
        raise ValueError("Список навыков слишком длинный.")
    skills = []
    for skill in raw.split(","):
        skill = " ".join(skill.split())
        if not skill:
            continue
        if len(skill) > 40:
            raise ValueError("Каждый навык должен быть не длиннее 40 символов.")
        if skill.casefold() not in {s.casefold() for s in skills}:
            skills.append(skill)
    if len(skills) > 12:
        raise ValueError("Укажите не больше 12 навыков через запятую.")
    discoverable = int(form.get("discoverable") == "1")
    if discoverable and (not class_name or not direction or not skills):
        raise ValueError("Для каталога заполните класс, направление и хотя бы один навык.")
    conn.execute("""INSERT INTO student_profiles(user_id,class_name,direction,skills_json,bio,discoverable)
        VALUES (?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET class_name=excluded.class_name,
        direction=excluded.direction, skills_json=excluded.skills_json, bio=excluded.bio,
        discoverable=excluded.discoverable""", (user_id, class_name, direction, json.dumps(skills, ensure_ascii=False), bio, discoverable))
    conn.commit()


def directory(conn, current_id, query="", direction="", class_name="", skill=""):
    rows = conn.execute("""SELECT p.*, u.username FROM student_profiles p JOIN users u ON u.id=p.user_id
        WHERE p.discoverable=1 AND u.role='student' AND u.id<>? ORDER BY u.username""", (current_id,)).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        skills = json.loads(item["skills_json"])
        haystack = " ".join([item["username"], item["class_name"], item["direction"], item["bio"], *skills]).casefold()
        if query.casefold() not in haystack or direction.casefold() not in item["direction"].casefold() or class_name.casefold() not in item["class_name"].casefold():
            continue
        if skill and not any(skill.casefold() in s.casefold() for s in skills):
            continue
        item["skills"] = skills
        result.append(item)
    return result


def invite_student(conn, sender_id, form):
    pid, uid = form_database_id(form.get("project_id")), form_database_id(form.get("student_id"))
    begin_project_write(conn, pid)
    try:
        project = conn.execute("SELECT p.* FROM projects p JOIN users u ON u.id=p.owner_id WHERE p.id=? AND p.owner_id=? AND u.role='student'", (pid, sender_id)).fetchone()
        target = conn.execute("""SELECT u.id FROM users u JOIN student_profiles p ON p.user_id=u.id
            WHERE u.id=? AND u.role='student' AND p.discoverable=1""", (uid,)).fetchone()
        if project is None:
            raise ValueError("Приглашать можно только в проект, которым вы владеете.")
        if target is None or target["id"] == sender_id:
            raise ValueError("Ученик недоступен для приглашения в каталоге.")
        uid = target["id"]
        pid = project["id"]
        if project["owner_id"] == uid or conn.execute("SELECT 1 FROM project_members WHERE project_id=? AND user_id=?", (pid, uid)).fetchone():
            raise ValueError("Ученик уже состоит в этой команде.")
        existing = conn.execute("SELECT state FROM team_invitations WHERE project_id=? AND invitee_id=?", (pid, uid)).fetchone()
        if existing and existing["state"] == "pending":
            raise ValueError("Приглашение уже отправлено. Дождитесь ответа ученика.")
        role, message = form.get("role_text", "").strip(), form.get("message", "").strip()
        if len(role) > 100 or len(message) > 500:
            raise ValueError("Роль — до 100 символов, сообщение — до 500.")
        conn.execute("""INSERT INTO team_invitations(project_id,sender_id,invitee_id,role_text,message,state)
            VALUES (?,?,?,?,?,'pending') ON CONFLICT(project_id,invitee_id) DO UPDATE SET
            sender_id=excluded.sender_id, role_text=excluded.role_text, message=excluded.message,
            state='pending', updated_at=CAST(CURRENT_TIMESTAMP AS TEXT)""", (pid, sender_id, uid, role, message))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def respond_to_invitation(conn, invitation_id, user_id, action):
    begin_invitation_write(conn, invitation_id, user_id)
    try:
        invitation = conn.execute("SELECT * FROM team_invitations WHERE id=? AND invitee_id=?", (invitation_id, user_id)).fetchone()
        if invitation is None:
            raise PermissionError("Это приглашение адресовано другому ученику.")
        if invitation["state"] != "pending" or action not in ("accept", "decline"):
            raise ValueError("Приглашение уже обработано или выбран неверный ответ.")
        owner = conn.execute("SELECT owner_id FROM projects WHERE id=?", (invitation["project_id"],)).fetchone()
        if owner is None or owner["owner_id"] != invitation["sender_id"]:
            raise ValueError("Приглашение устарело: владелец проекта изменился.")
        if action == "accept":
            conn.execute("INSERT INTO project_members(project_id,user_id) VALUES (?,?) ON CONFLICT(project_id,user_id) DO NOTHING", (invitation["project_id"], user_id))
            conn.execute("""INSERT INTO team_member_roles(project_id,user_id,role_text) VALUES (?,?,?)
                ON CONFLICT(project_id,user_id) DO UPDATE SET role_text=excluded.role_text""", (invitation["project_id"], user_id, invitation["role_text"]))
        conn.execute("UPDATE team_invitations SET state=?,updated_at=CAST(CURRENT_TIMESTAMP AS TEXT) WHERE id=?",
                     ("accepted" if action == "accept" else "declined", invitation_id))
        conn.commit()
        return invitation["project_id"]
    except Exception:
        conn.rollback()
        raise


def change_team(conn, project_id, owner_id, form):
    begin_project_write(conn, project_id)
    try:
        if conn.execute('SELECT 1 FROM projects WHERE id=? AND owner_id=?', (project_id, owner_id)).fetchone() is None:
            raise PermissionError('Владелец проекта изменился. Обновите страницу перед управлением командой.')
        action = form.get("action")
        if action == "cancel":
            cur = conn.execute("UPDATE team_invitations SET state='cancelled',updated_at=CAST(CURRENT_TIMESTAMP AS TEXT) WHERE id=? AND project_id=? AND state='pending'",
                               (form_database_id(form.get("invitation_id")), project_id))
            if not cur.rowcount:
                raise ValueError("Приглашение уже обработано или не относится к проекту.")
        elif action == "role":
            uid, role = form_database_id(form.get("student_id")), form.get("role_text", "").strip()
            member = conn.execute("""SELECT 1 FROM project_members m JOIN users u ON u.id=m.user_id
                WHERE m.project_id=? AND m.user_id=? AND u.role='student'""", (project_id, uid)).fetchone()
            if not member or len(role) > 100:
                raise ValueError("Выберите ученика команды и укажите роль до 100 символов.")
            conn.execute("""INSERT INTO team_member_roles(project_id,user_id,role_text) VALUES (?,?,?)
                ON CONFLICT(project_id,user_id) DO UPDATE SET role_text=excluded.role_text""", (project_id, uid, role))
        else:
            raise ValueError("Неизвестное действие с командой.")
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def hidden_token(token):
    return f'<input type="hidden" name="csrf_token" value="{escape(token, quote=True)}">'


def render_profile(profile, token, form=None):
    values = form or {**profile, "skills": ", ".join(json.loads(profile["skills_json"]))}
    checked = form.get("discoverable") == "1" if form is not None else bool(profile["discoverable"])
    return f'''<section class="card"><h2>Учебный профиль</h2><p>Например, ученик ИТ-класса может отвечать за код, а ученик инженерного — за конструкцию.</p>
        <form method="post" class="team-profile-form">{hidden_token(token)}
        <label>Класс<input name="class_name" maxlength="30" placeholder="Например, 10А" value="{escape(values.get('class_name',''), quote=True)}"></label>
        <label>Направление<input name="direction" maxlength="60" placeholder="ИТ, инженерное, гуманитарное…" value="{escape(values.get('direction',''), quote=True)}"></label>
        <label>Навыки через запятую<input name="skills" maxlength="600" placeholder="Python, 3D-моделирование, презентации" value="{escape(values.get('skills',''), quote=True)}"></label>
        <p>До 12 навыков. Укажите то, с чем готовы помогать команде.</p>
        <label>О себе<textarea name="bio" maxlength="500" rows="3" placeholder="Что интересно делать в проекте">{escape(values.get('bio',''))}</textarea></label>
        <label class="team-checkbox"><input type="checkbox" name="discoverable" value="1" {'checked' if checked else ''}>Показывать мой профиль в каталоге участников</label>
        <p>Если включить каталог, вошедшие пользователи увидят логин, класс, направление, навыки и описание. При отключении профиль исчезнет из каталога; отправленные вам приглашения останутся.</p>
        <button data-ui-icon="save">Сохранить профиль</button></form></section>'''


def render_directory(candidates, projects, invitations, token, filters, is_student, selected_project=None):
    body = '<div class="team-toolbar"><a class="teacher-primary-link" href="/skills">Мои навыки</a></div>' if is_student else ''
    if is_student:
        body += '<section class="card" id="team-invitations" tabindex="-1"><h2>Приглашения в команды</h2>'
        if not invitations:
            body += '<p>Приглашений пока нет.</p>'
        for item in invitations:
            body += f'''<article class="team-invite"><h3>{escape(item['project_name'])}</h3><p>От {escape(item['sender_name'])} · Роль: {escape(item['role_text'] or 'Обсудите с командой')}</p>
                <p class="team-text">{escape(item['message'])}</p><form method="post" action="/teams/invitations/{item['id']}/respond" class="team-actions">{hidden_token(token)}
                <button name="action" value="accept" data-ui-icon="check">Принять приглашение</button><button class="secondary" name="action" value="decline" data-ui-icon="close">Отказаться</button></form></article>'''
        body += '</section>'
    filtered = any(filters.values())
    expanded = ' open' if any(filters[k] for k in ('skill', 'direction', 'class_name')) else ''
    directory_url = f'/teams?project={selected_project}#people' if selected_project else '/teams#people'
    project_input = f'<input type="hidden" name="project" value="{selected_project}">' if selected_project else ''
    options = ''.join(f'<option value="{p["id"]}"{" selected" if p["id"] == selected_project else ""}>{escape(p["name"])}</option>'
                      for p in projects)
    reset = f'<a class="action-link" href="{directory_url}">Сбросить</a>' if filtered else ''
    body += f'''<h2 id="people" tabindex="-1">Найти участников</h2>
        <form method="get" class="team-filters directory-search" action="/teams#people">{project_input}
        <label>Поиск учеников<input name="q" placeholder="Логин, навык или интерес" value="{escape(filters['q'], quote=True)}"></label>
        <button data-ui-icon="search">Найти</button>
        <details{expanded}><summary>Фильтры</summary><div>
        <label>Навык<input name="skill" value="{escape(filters['skill'], quote=True)}"></label>
        <label>Направление<input name="direction" value="{escape(filters['direction'], quote=True)}"></label>
        <label>Класс<input name="class_name" value="{escape(filters['class_name'], quote=True)}"></label></div></details>
        {reset}</form><p>Найдено участников: {len(candidates)}</p><div class="team-directory">'''
    for item in candidates:
        tags = ''.join(f'<span class="team-skill">{escape(skill)}</span>' for skill in item['skills'])
        body += f'''<article class="card team-person"><h2>{escape(item['username'])}</h2><p>{escape(item['class_name'])} · {escape(item['direction'])}</p><div class="team-skills">{tags}</div><p class="team-text">{escape(item['bio'])}</p>'''
        if projects:
            body += f'''<details><summary data-ui-icon="team">Пригласить в проект</summary><form method="post" action="/teams/invite" class="team-invite-form">{hidden_token(token)}
                <input type="hidden" name="student_id" value="{item['user_id']}"><label>Проект<select name="project_id">{options}</select></label>
                <label>Роль в команде<input name="role_text" maxlength="100" placeholder="Например, разработчик"></label>
                <label>Сообщение<textarea name="message" maxlength="500" rows="2"></textarea></label><button data-ui-icon="send">Отправить приглашение</button></form></details>'''
        body += '</article>'
    body += '</div>'
    if not candidates:
        body += '<section class="empty"><h3>Участники пока не найдены</h3><p>Измените фильтры или попросите учеников заполнить навыки и включить показ в каталоге.</p></section>'
    if not projects:
        body += '<p>Для приглашения участников создайте свой проект. Уже существующие проекты можно открыть с главной страницы.</p>'
    return body


def task_brief(pid, member, tasks, today):
    if not tasks:
        return '<span class="roster-muted">Нет задач</span><span class="roster-muted roster-none">—</span>'
    done = sum(t['status'] == 'done' for t in tasks)
    next_task = min((t for t in tasks if t['status'] != 'done'),
                    key=lambda t: task_sort_key(t, 'deadline'), default=None)
    progress = f'''<a class="roster-progress" href="/next/project/{pid}?tab=tasks&amp;assignee={member['id']}">
        <span>Готово {done} из {len(tasks)} {icon("arrow")}</span>
        <progress value="{done}" max="{len(tasks)}" aria-label="Выполнено задач"></progress></a>'''
    if not next_task:
        return progress + f'<span class="roster-finished">{icon("check")} Все задачи выполнены</span>'
    due = deadline_info(next_task['deadline'], next_task['status'], today)
    date = due['display_date'] if due['state'] == 'future' else due['label']
    stage = f"?view_stage={next_task['stage_number']}" if next_task['stage_number'] else ''
    return progress + f'''<a class="roster-next" href="/project/{pid}{stage}#task-{next_task['id']}">
        {escape(next_task['title'])}<small class="{due['css']}">{icon("calendar")}{date}</small></a>'''


def roster_member(member, editable, token):
    name = escape(member['username'])
    role = 'Руководитель' if member['role'] == 'teacher' else 'Владелец' if member['is_owner'] else 'Ученик'
    if member['role'] == 'student' and member['role_text']:
        role += ' · ' + escape(member['role_text'])
    profile = ''
    if member['discoverable'] and member['role'] == 'student':
        tags = [member['class_name'], member['direction'], *json.loads(member['skills_json'])]
        if any(tags):
            profile = '<small>' + ' · '.join(escape(tag) for tag in tags if tag) + '</small>'
    if editable and member['is_member']:
        role = f'''<details><summary aria-label="Роль в команде, {name}">{role} {icon('edit')}</summary>
           <form method="post">{hidden_token(token)}
           <input type="hidden" name="action" value="role">
           <input type="hidden" name="student_id" value="{member['id']}">
           <label>Роль в команде<input name="role_text" maxlength="100" value="{escape(member['role_text'] or '',quote=True)}"></label>
           <button class="secondary" data-ui-icon="save">Сохранить роль</button></form></details>'''
    return f'''<div class="roster-person"><b aria-hidden="true">{escape(initials(member['username']))}</b>
        <div><strong>{name}</strong>{role}{profile}</div></div>'''


def render_team(conn, project_id, owner, token):
    members = conn.execute("""SELECT u.id,u.username,u.role,p.class_name,p.direction,p.skills_json,p.discoverable,
        r.role_text, u.id=pr.owner_id AS is_owner, m.user_id IS NOT NULL AS is_member
        FROM projects pr JOIN users u ON u.id IN (SELECT user_id FROM project_members WHERE project_id=?
            UNION SELECT owner_id FROM projects WHERE id=?)
        LEFT JOIN project_members m ON m.project_id=pr.id AND m.user_id=u.id
        LEFT JOIN student_profiles p ON p.user_id=u.id
        LEFT JOIN team_member_roles r ON r.project_id=pr.id AND r.user_id=u.id
        WHERE pr.id=? ORDER BY is_owner DESC,u.username""", (project_id, project_id, project_id)).fetchall()
    assigned = defaultdict(list)
    for task in conn.execute("""SELECT id,title,status,deadline,assignee_id,stage_number
            FROM tasks WHERE project_id=? AND assignee_id IS NOT NULL""", (project_id,)).fetchall():
        assigned[task['assignee_id']].append(task)
    today = business_today()
    students = [m for m in members if m['role'] == 'student']
    teachers = [m for m in members if m['role'] == 'teacher']
    actions = f'<a class="action-link" href="/teams#people">{icon("search")} Каталог учеников</a>'
    if owner:
        actions = f'''<a class="action-link" href="/project/{project_id}#project-members">{icon('settings')} Управление составом</a>
            <a class="teacher-primary-link" href="/teams?project={project_id}#people">{icon('plus')} Пригласить</a>'''
    body = f'''<div class="roster">
        <div class="roster-head"><h2>Участники <span>{len(members)}</span></h2>{actions}</div>
        <div class="roster-list">
        <div class="roster-grid roster-labels" aria-hidden="true"><span>Ученик и роль</span><span>Задачи</span><span>Ближайшая задача</span></div>'''
    for member in students:
        body += (f'<article class="roster-grid">{roster_member(member, owner, token)}'
                 + task_brief(project_id, member, assigned[member['id']], today) + '</article>')
    if not students:
        body += '<div class="roster-line">В команде пока нет учеников</div>'
    for teacher in teachers:
        body += f'<div class="roster-line roster-mentor">{roster_member(teacher, False, token)}</div>'
    if not teachers:
        connect = f'<a href="/supervision?project={project_id}">Подключить учителя {icon("arrow")}</a>' if owner else ''
        body += f'<div class="roster-line roster-mentor">Руководитель пока не назначен{connect}</div>'
    body += '</div>'
    if owner:
        pending = conn.execute("""SELECT i.*,u.username FROM team_invitations i JOIN users u ON u.id=i.invitee_id
            WHERE i.project_id=? AND i.state='pending' ORDER BY i.id DESC""", (project_id,)).fetchall()
        if pending:
            body += f'<h2>Ждём ответа <span>{len(pending)}</span></h2><div class="roster-list">'
            for invitation in pending:
                body += f'''<div class="roster-line">
                    <div class="roster-person"><b aria-hidden="true">{icon("mail")}</b>
                    <div><strong>{escape(invitation['username'])}</strong>{escape(invitation['role_text'] or "Ученик")}</div></div>
                    <form method="post">{hidden_token(token)}<input type="hidden" name="invitation_id" value="{invitation['id']}">
                    <button class="secondary" name="action" value="cancel" data-ui-icon="close">Отменить приглашение</button></form></div>'''
            body += '</div>'
    return body + '</div>'
