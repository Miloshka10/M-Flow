"""Private, session-bound management for the configured site owner."""
from contextlib import closing
from datetime import datetime, timezone, timedelta
import hmac
import os
import secrets
import time
from urllib.parse import urlencode

from flask import abort, make_response, redirect, render_template, request, session
from werkzeug.security import check_password_hash

from account_names import name_key, name_taken
from auth_security import begin_auth_write, fingerprint
from database import execute_schema, PostgresConnection, INTEGRITY_ERRORS, form_database_id


ROOT = '/profile/manage'
PAGE = 24
LABELS = {'unlock': 'Вход в управление', 'lock': 'Выход из управления',
          'rename': 'Изменено имя', 'block': 'Доступ закрыт', 'unblock': 'Доступ открыт',
          'revoke': 'Сеансы завершены', 'delete': 'Удалено', 'retire': 'Аккаунт удалён с сохранением авторства', 'role': 'Изменена роль'}


def initialize(conn):
    execute_schema(conn, """CREATE TABLE IF NOT EXISTS owner_blocks (
        user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        retired INTEGER NOT NULL DEFAULT 0 CHECK(retired IN (0,1)))""")
    execute_schema(conn, """CREATE TABLE IF NOT EXISTS owner_grants (
        token_hash TEXT PRIMARY KEY REFERENCES auth_sessions(token_hash) ON DELETE CASCADE,
        proof TEXT NOT NULL, expires INTEGER NOT NULL)""")
    # Keep audit identifiers after deletion, but never store emails, secrets or work text.
    execute_schema(conn, """CREATE TABLE IF NOT EXISTS owner_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, actor INTEGER NOT NULL,
        action TEXT NOT NULL, kind TEXT NOT NULL, target INTEGER NOT NULL, happened INTEGER NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_owner_events_target ON owner_events(kind,target,id)")


def eligible(user, email):
    return bool(user and email and user['username'] == 'Dev'
                and os.environ.get('M_FLOW_OWNER_ID') == str(user['id']))


def record(conn, actor, action, kind, target):
    conn.execute("""INSERT INTO owner_events(actor,action,kind,target,happened)
        VALUES(?,?,?,?,?)""", (actor, action, kind, target, int(time.time())))


def remove_project(conn, pid):
    # Explicit, ordered deletion. Keep class enrolment and unrelated submissions.
    history = '(SELECT id FROM work_history WHERE project_id=?)'
    files = f'(SELECT id FROM submission_attachments WHERE history_id IN {history})'
    for table in ('analysis_requests', 'class_analysis_jobs', 'submission_analyses'):
        conn.execute(f'DELETE FROM {table} WHERE history_id IN {history}', (pid,))
    for table in ('project_criterion_reviews', 'project_criterion_responses'):
        conn.execute(f'DELETE FROM {table} WHERE criterion_id IN (SELECT id FROM project_criteria WHERE project_id=?)', (pid,))
    conn.execute(f'DELETE FROM material_notes WHERE attachment_id IN {files}', (pid,))
    conn.execute(f'DELETE FROM submission_attachments WHERE history_id IN {history}', (pid,))
    conn.execute('DELETE FROM task_updates WHERE task_id IN (SELECT id FROM tasks WHERE project_id=?)', (pid,))
    conn.execute('UPDATE learning_group_members SET project_id=NULL WHERE project_id=?', (pid,))
    for table in ('group_assignment_projects', 'notifications', 'project_passports', 'project_criteria',
                  'work_history', 'work_history_sources', 'project_defense_plans', 'project_defenses',
                  'project_assessments', 'project_stages', 'team_member_roles', 'team_invitations',
                  'supervision_requests', 'tasks', 'project_members'):
        conn.execute(f'DELETE FROM {table} WHERE project_id=?', (pid,))
    conn.execute('DELETE FROM projects WHERE id=?', (pid,))


def linked(conn, uid):
    # Do not silently drop membership, authorship, reviews or teaching responsibilities.
    for table, field in (('projects','owner_id'), ('project_members','user_id'),
                         ('learning_groups','teacher_id'), ('learning_group_members','student_id'),
                         ('tasks','assignee_id'), ('work_history','actor_id'),
                         ('project_assessments','teacher_id'), ('project_assessments','student_id'),
                         ('teacher_invitations','teacher_id'), ('group_assignment_projects','student_id'),
                         ('project_stages','submitted_by'), ('project_stages','reviewed_by'),
                         ('project_defenses','author_id'), ('project_defenses','reviewer_id'),
                         ('task_updates','user_id'), ('team_invitations','sender_id'),
                         ('team_invitations','invitee_id'), ('supervision_requests','target_id'),
                         ('supervision_requests','owner_id'), ('material_notes','teacher_id'),
                         ('work_history','author_id'), ('work_history','reviewer_id'),
                         ('project_defense_plans','updated_by'), ('project_passports','created_by')):
        if conn.execute(f'SELECT 1 FROM {table} WHERE {field}=? LIMIT 1', (uid,)).fetchone():
            return True
    return False


USERS = """SELECT u.id, u.username AS name, u.role, b.user_id AS blocked,b.retired,
    ((SELECT COUNT(*) FROM project_members m WHERE m.user_id=u.id) +
     (SELECT COUNT(*) FROM projects p WHERE p.owner_id=u.id AND NOT EXISTS
      (SELECT 1 FROM project_members m WHERE m.user_id=u.id AND m.project_id=p.id))) AS total
    FROM users u LEFT JOIN owner_blocks b ON b.user_id=u.id"""
PROJECTS = """SELECT p.id,p.name,p.owner_id,u.username,
    (SELECT COUNT(*) FROM tasks t WHERE t.project_id=p.id) AS total,
    (SELECT COUNT(*) FROM work_history w WHERE w.project_id=p.id) AS versions
    FROM projects p LEFT JOIN users u ON u.id=p.owner_id"""


def get_item(conn, tab, target):
    query = USERS + ' WHERE u.id=?' if tab == 'users' else PROJECTS + ' WHERE p.id=?'
    item = conn.execute(query, (target,)).fetchone()
    if not item:
        abort(404)
    return dict(item)


def signature(conn, secret, tab, item, proof):
    last = conn.execute('SELECT MAX(id) FROM owner_events WHERE kind=? AND target=?',
                        (tab, item['id'])).fetchone()[0]
    return fingerprint(secret, 'owner-form', proof, tab, list(item.values()), last)


def mutate(conn, actor, tab, item, action):
    target = item['id']
    account = tab == 'users'
    if account and (actor == target or (item['retired'] and action != 'delete')):
        abort(403)
    if action == 'rename':
        name = request.form.get('name', '').strip()
        if not (3 if account else 1) <= len(name) <= (30 if account else 80) or any(
                not ch.isprintable() for ch in name):
            raise ValueError('Проверьте длину и символы в названии.')
        if name == item['name']:
            raise ValueError('Имя уже сохранено.')
        if account:
            if name_key(name) == 'dev' or (name_key(name) != name_key(item['name']) and name_taken(conn, name)):
                raise ValueError('Логин занят.')
            conn.execute('UPDATE users SET username=? WHERE id=?', (name, target))
        else:
            conn.execute('UPDATE projects SET name=? WHERE id=?', (name, target))
    elif action == 'delete' or (account and action == 'retire'):
        if request.form.get('confirm') != item['name'] or request.form.get('agree') != 'yes':
            raise ValueError('Введите точное имя и подтвердите удаление.')
        if account:
            if linked(conn, target) != (action == 'retire'):
                raise ValueError('Связи аккаунта изменились. Проверьте карточку заново.')
            conn.execute('DELETE FROM notifications WHERE recipient_id=?', (target,))
            for table in ('student_profiles', 'notification_preferences', 'auth_sessions'):
                conn.execute(f'DELETE FROM {table} WHERE user_id=?', (target,))
            if action == 'retire':
                # Preserve the ID and reserve the login so no new user can claim this authorship.
                conn.execute('DELETE FROM account_email_tokens WHERE user_id=?', (target,))
                conn.execute('DELETE FROM account_emails WHERE user_id=?', (target,))
                conn.execute("UPDATE users SET password='' WHERE id=?", (target,))
                conn.execute("""INSERT INTO owner_blocks(user_id,retired) VALUES(?,1)
                    ON CONFLICT(user_id) DO UPDATE SET retired=1""", (target,))
            else:
                conn.execute('DELETE FROM users WHERE id=?', (target,))
        else:
            remove_project(conn, target)
    elif account and action == 'role':
        new_role = request.form.get('role')
        if new_role not in ('teacher', 'student') or new_role == item['role']:
            raise ValueError('Выберите другую роль.')
        if linked(conn, target):
            raise ValueError('Роль связана с учебными данными. Смена недоступна.')
        conn.execute('UPDATE users SET role=? WHERE id=?', (new_role, target))
    elif account and action == 'block' and not item['blocked']:
        conn.execute('INSERT INTO owner_blocks(user_id) VALUES(?)', (target,))
    elif account and action == 'unblock' and item['blocked']:
        conn.execute('DELETE FROM owner_blocks WHERE user_id=?', (target,))
    elif not account or action != 'revoke':
        abort(400)
    if account and action not in ('delete','retire'):
        conn.execute('DELETE FROM auth_sessions WHERE user_id=?', (target,))
        conn.execute('DELETE FROM account_email_tokens WHERE user_id=?', (target,))
    record(conn, actor, action, tab, target)


def browse(conn, tab, query, scope, page):
    offset = (page - 1) * PAGE
    if tab == 'events':
        rows = [dict(r) for r in conn.execute('SELECT * FROM owner_events ORDER BY id DESC LIMIT ? OFFSET ?',
                                              (PAGE + 1, offset))]
        for r in rows:
            r['stamp'] = datetime.fromtimestamp(r['happened'], timezone(timedelta(hours=3))).strftime('%d.%m.%Y · %H:%M')
        return rows
    account = tab == 'users'
    sql = USERS if account else PROJECTS
    key = 'u.id' if account else 'p.id'
    filters = {'student': "u.role='student'", 'teacher': "u.role='teacher'", 'blocked': 'b.retired=0', 'retired': 'b.retired=1'}
    if account and scope in filters:
        sql += ' WHERE ' + filters[scope]
    sql += ' ORDER BY ' + key + ' DESC'
    if not query:
        return list(conn.execute(sql + ' LIMIT ? OFFSET ?', (PAGE + 1, offset)))
    # SQLite lower() is ASCII-only, so match Cyrillic names in Python.
    import itertools
    match = name_key(query)
    found = (r for r in conn.execute(sql) if str(r['id']) == query.lstrip('#')
             or match in name_key(r['name']) or (not account and match in name_key(r['username'] or '')))
    return list(itertools.islice(found, offset, offset + PAGE + 1))

def view(user, get_db, csrf_token, auth_attempt, secret):
    if not eligible(user, True):
        abort(404)
    actor = user['id']
    token = fingerprint(secret, 'session', session['auth_token'])
    post = request.method == 'POST'
    action = request.form.get('action') if post else None
    tab = request.args.get('tab', 'users')
    if tab not in ('users', 'projects', 'events'):
        abort(404)
    query = request.args.get('q', '').strip()[:80]
    scope = request.args.get('scope', '') if tab == 'users' else ''
    try:
        page = min(100000, form_database_id(request.args.get('page', 1)))
        target = form_database_id(request.args['id']) if 'id' in request.args else None
    except ValueError:
        abort(404)
    if tab == 'events' and target:
        abort(404)

    def link(section=tab, uid=None, n=page):
        params = dict(tab=section)
        if section == tab:
            params.update({k:v for k,v in [('q',query), ('scope',scope), ('page',n if n > 1 else None)] if v})
        if uid:
            params['id'] = uid
        return ROOT + '?' + urlencode(params)

    def show(status=200, **values):
        response = make_response(render_template('owner.html', csrf=csrf_token(), link=link, tab=tab, labels=LABELS,
            actor=actor, q=query, scope=scope, page=page, **values), status)
        response.headers['Content-Security-Policy'] = ("default-src 'none'; style-src 'self'; font-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Robots-Tag'] = 'noindex, nofollow'
        return response

    if action == 'unlock':
        retry, _ = auth_attempt('login', 'owner-' + str(actor))
        if retry:
            return show(429, error=f'Повторите через {retry} с.')
        with closing(get_db()) as conn:
            row = conn.execute('SELECT password FROM users WHERE id=?', (actor,)).fetchone()
        password = request.form.get('password', '')
        if not row or not 1 <= len(password) <= 256 or not check_password_hash(row['password'], password):
            return show(403, error='Не удалось подтвердить пароль.')

    with closing(get_db()) as conn:
        if post:
            begin_auth_write(conn)
        current = conn.execute("""SELECT u.id,u.username,e.email FROM auth_sessions s
            JOIN users u ON s.user_id=u.id JOIN account_emails e ON e.user_id=u.id
            WHERE s.token_hash=? AND u.id=? AND s.expires>?
            AND NOT EXISTS(SELECT 1 FROM owner_blocks b WHERE b.user_id=u.id)""",
            (token, actor, int(time.time()))).fetchone()
        if not current or not eligible(current, current['email']):
            abort(404)
        if action in ('unlock', 'lock'):
            conn.execute('DELETE FROM owner_grants WHERE token_hash=?', (token,))
            if action == 'unlock':
                nonce = secrets.token_urlsafe(32)
                conn.execute('INSERT INTO owner_grants(token_hash,proof,expires) VALUES(?,?,?)',
                    (token, fingerprint(secret, 'owner', token, nonce), int(time.time()) + 600))
                session['owner_nonce'] = nonce
            else:
                session.pop('owner_nonce', None)
            record(conn, actor, action, 'users', actor)
            conn.commit()
            return redirect(link(uid=target) if action == 'unlock' else '/profile', code=303)

        proof = fingerprint(secret, 'owner', token, session.get('owner_nonce', ''))
        grant = conn.execute('SELECT expires FROM owner_grants WHERE token_hash=? AND proof=? AND expires>?',
                             (token, proof, int(time.time()))).fetchone()
        if not grant:
            return show(403, error='Время доступа истекло. Подтвердите пароль и повторите действие.') if post else show()
        if post and not target:
            abort(400)
        item = None
        detail = {}
        if target:
            if post and isinstance(conn, PostgresConnection):
                table = 'users' if tab == 'users' else 'projects'
                conn.execute(f'SELECT id FROM {table} WHERE id=? FOR UPDATE', (target,))
            item = get_item(conn, tab, target)
            version = signature(conn, secret, tab, item, proof)
            if post:
                if not secrets.compare_digest(version.encode(), request.form.get('version','').encode()):
                    return show(409, unlocked=True, error='Данные изменились. Откройте запись заново.', conflict=True)
                try:
                    mutate(conn, actor, tab, item, action)
                    conn.commit()
                    session['owner_message'] = LABELS[action]
                    return redirect(link(uid=None if action in ('delete','retire') else target), code=303)
                except (ValueError, *INTEGRITY_ERRORS) as exc:
                    conn.rollback()
                    message = str(exc) if isinstance(exc, ValueError) else 'Есть связанные записи. Изменения отменены.'
                    return show(409, unlocked=True, error=message, conflict=True)
            detail['version'] = version
            if tab == 'users':
                detail['projects'] = conn.execute("""SELECT p.id,p.name,p.owner_id FROM projects p
                    WHERE p.owner_id=? OR EXISTS (SELECT 1 FROM project_members m
                    WHERE m.project_id=p.id AND m.user_id=?) ORDER BY p.id DESC""", (target,target)).fetchall()
                detail['sessions'] = conn.execute('SELECT COUNT(*) FROM auth_sessions WHERE user_id=? AND expires>?',
                                                 (target,int(time.time()))).fetchone()[0]
                detail['linked'] = linked(conn, target)
            else:
                detail['members'] = conn.execute("""SELECT u.id,u.username,u.role FROM users u WHERE u.id=?
                    OR EXISTS (SELECT 1 FROM project_members m WHERE m.user_id=u.id AND m.project_id=?)
                    ORDER BY u.username""", (item['owner_id'],target)).fetchall()
                detail['stages'] = conn.execute("""SELECT number,state,result,teacher_comment FROM project_stages
                    WHERE project_id=? ORDER BY number""", (target,)).fetchall()
                detail['tasks'] = conn.execute("""SELECT t.title,t.status,u.username FROM tasks t LEFT JOIN users u
                    ON t.assignee_id=u.id WHERE t.project_id=? ORDER BY t.id DESC""", (target,)).fetchall()
        counts = conn.execute("""SELECT (SELECT COUNT(*) FROM users) AS people,
            (SELECT COUNT(*) FROM projects) AS projects, (SELECT COUNT(*) FROM owner_blocks WHERE retired=0) AS blocked""").fetchone()
        rows = [] if item else browse(conn, tab, query, scope, page)
        return show(unlocked=True, counts=counts, item=item, rows=rows[:PAGE], more=len(rows)>PAGE,
                    notice=session.pop('owner_message', ''), **detail)
