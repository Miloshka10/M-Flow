from flask import (
    Flask,
    Request,
    request,
    redirect,
    session,
    flash,
    jsonify,
    get_flashed_messages,
    g,
    has_request_context,
    send_file,
    render_template
)
import os
import mimetypes
from contextlib import closing, nullcontext
from database import DATABASE_ERRORS
from functools import wraps
from werkzeug.security import (
    check_password_hash,
    generate_password_hash
)
from html import escape
from io import BytesIO
import json
import secrets
import time
from urllib.parse import urlencode, urlsplit, parse_qsl
from datetime import timedelta
from auth_security import (initialize_auth, reserve_attempt, client_source, proxy_networks,
                           new_session, revoke_session, replace_password, fingerprint, SESSION_SECONDS, begin_auth_write)
from account_names import name_key, name_taken, login_user
import account_mail
from account_mail_view import profile_panel, public_form as mail_form, token_field, email_panel, account_assets
from data_notice import render_data_notice
from collections import defaultdict
from deadlines import business_today, deadline_info, deadline_text, parse_deadline, urgent_tasks, TIMEZONE_LABEL, format_timestamp
from deadlines import DEADLINE_FILTERS, TASK_SORTS, matches_deadline, task_sort_key
from notifications import (initialize_notifications, notify, notify_project,
                           notification_feed, mark_read, render_bell, render_items,
                           muted_notification_groups, save_notification_groups)
from settings_view import render_settings
from project_rules import has_project_teacher
from teacher_supervision import (initialize_supervision, create_invite, preview_invite, request_connection,
                                invitation_action, request_end, respond_request, render_hub, participant)
from auth_security import reserve_supervision_attempt
from learning_groups import (initialize_groups, create_group, preview_code as preview_group_code,
                             join_group, change_group, own_groups, group_for, roster,
                             render_groups, render_group, GROUPS_PAGE_SIZE)
from teacher_queue import WORK_KINDS, WORK_SORTS, project_matches, queue_page, render_queue
from dashboard_view import student_dashboard
from design_suite import cabinet_shortcuts
import group_assignments as assignments
import review_center
from teacher_overview import load_teacher_projects
from graphics import illustration
from project_workspace import render_workspace, task_deadline
from project_work import render_project_work
from navigation import bounded_page, page_links, project_navigation, project_list_url
from ui_components import notice
from interface import APPEARANCE_VERSION, access_footer, access_header, appearance_assets, document_title, icon, shell_header
from student_results import parameters as result_parameters, load_results, render_results, load_focus, load_project_states
from grading import CRITERIA, MAX_SCORE, RUBRIC_VERSION, parse_scores, summarize, load_scores, assessment_version
from project_stages import (initialize_stages, get_stages, stages_from_rows, stage_summary, stage_label,
                            change_stage, render_stages, STAGE_DESCRIPTIONS, STATE_LABELS)
from teamwork import (initialize_teamwork, profile_for, save_profile, directory, invite_student,
                      respond_to_invitation, change_team, render_profile as render_skill_profile,
                      render_directory, render_team)
from video_defense import initialize_defenses, defense_for, change_defense, render_defense, DEFENSE_STATES
from defense_preparation import initialize_preparation, plan_for, save_plan, render_preparation
from work_history import initialize_history, history_parameters, load_history, render_history
from submission_attachments import (LIMIT_TEXT, REQUEST_SIZE, initialize_attachments, read_uploads,
                                    readable_attachment, attachment_metadata)
import submission_analysis
from material_preview import preview_content
import material_notes
from itsdangerous import BadData, URLSafeSerializer
import class_analysis
import project_criteria
import project_passport
from task_board import initialize_task_board, task_fields, board_return, render_filters, create_form, task_edit_fields
from database import (DatabaseSettings, DatabaseUnavailable, INTEGRITY_ERRORS,
                      PostgresConnection, connect_database, execute_schema_script,
                      table_columns, insert_id, begin_project_write, initialization_settings, form_database_id)


class MFlowRequest(Request):
    @property
    def max_content_length(self):
        if self.endpoint == 'project_stage_page' and self.method == 'POST' and self.mimetype == 'multipart/form-data':
            return REQUEST_SIZE
        return super().max_content_length


# Windows may not have a system MIME registration for WebP.
mimetypes.add_type('image/webp', '.webp')
app = Flask(__name__)
app.request_class = MFlowRequest
DEBUG_MODE = os.environ.get("M_FLOW_DEBUG") == "1"

SECRET_KEY = os.environ.get("M_FLOW_SECRET_KEY")

if not SECRET_KEY:
    if DEBUG_MODE:
        SECRET_KEY = "m-flow-dev-only-key"
    else:
        raise RuntimeError(
            "Задайте переменную окружения M_FLOW_SECRET_KEY "
            "(длинная случайная строка)."
        )

app.config.update(
    SECRET_KEY=SECRET_KEY,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=not DEBUG_MODE,
    PERMANENT_SESSION_LIFETIME=timedelta(seconds=SESSION_SECONDS),
    MAX_CONTENT_LENGTH=1024 * 1024,
    TEACHER_REGISTRATION_CODE=os.environ.get('M_FLOW_TEACHER_CODE', ''),
)
app.config['MAIL_SETTINGS'] = account_mail.MailSettings.from_environment()
app.config['PUBLIC_ORIGIN'] = account_mail.public_origin(os.environ.get('M_FLOW_PUBLIC_URL', ''))
app.config['MAIL_DISPATCHER'] = account_mail.MailDispatcher(
    lambda: app.logger.warning('Account email delivery failed; details omitted.'),
    gate=lambda settings: account_mail.emailjs_gate(get_db, SECRET_KEY, settings.public_key))
TRUSTED_AUTH_PROXIES = proxy_networks(os.environ.get('M_FLOW_TRUSTED_PROXY_CIDRS', ''))
# Unknown usernames still do one password verification, rather than returning early.
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe(32))


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def csrf_input():
    return f'<input type="hidden" name="csrf_token" value="{escape(csrf_token(), quote=True)}">'


@app.before_request
def protect_mutations():
    if request.method in ("GET", "HEAD", "OPTIONS") or request.endpoint is None:
        return
    if request.method not in request.url_rule.methods:
        return
    public_auth = {"login", "register", "teacher_login", "teacher_register", 'forgot_password', 'reset_password_page', 'confirm_email_page', 'settings_language'}
    if request.endpoint not in public_auth and get_current_user() is None:
        # Expired authentication is reported before CSRF; no mutation can run.
        session.clear()
        if request.is_json:
            return jsonify(success=False, error="Сессия завершена. Войдите в аккаунт заново."), 401
        return redirect("/teacher/login" if request.path.startswith("/teacher") else "/login")
    expected = session.get("csrf_token")
    submitted = request.headers.get("X-CSRF-Token") if request.is_json else request.form.get("csrf_token")
    if not (isinstance(expected, str) and isinstance(submitted, str)
            and 0 < len(submitted) <= 128
            and secrets.compare_digest(expected.encode(), submitted.encode())):
        message = "Форма устарела или сессия изменилась. Обновите страницу и повторите действие."
        if request.is_json:
            return jsonify(success=False, error=message, code="csrf_failed"), 400
        return render_error_page("Форма устарела", message, 400)


@app.after_request
def protect_private_page_cache(response):
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    # Compatible first layer: script/style restrictions need a separate inline
    # asset audit. This policy does not pretend to prevent every possible XSS.
    response.headers.setdefault('Content-Security-Policy', "object-src 'none'; base-uri 'self'; frame-ancestors 'none'")
    # HSTS can cross a TLS-terminating proxy without granting trust to XFP/XFF.
    # Browsers ignore HSTS received over plain HTTP. A fixed canonical HTTPS
    # origin is deployment intent, not authentication or request-scheme evidence.
    origin = app.config.get('PUBLIC_ORIGIN', '')
    canonical_https = bool(origin and request.host.lower() == urlsplit(origin).netloc.lower())
    if request.is_secure or canonical_https:
        response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000')
    if response.mimetype == "text/html" or (request.method not in ("GET", "HEAD", "OPTIONS")):
        response.headers["Cache-Control"] = "no-store"
    return response


def render_page(html, title=None):
    # Страницы собираются f-строками с экранированием через escape().
    # Отдаём их как есть: пропускать через Jinja нельзя, иначе
    # {{ ... }} из пользовательских данных будет выполнен как код.
    if '<main' in html and 'id="main-content"' not in html:
        html = html.replace('<main', '<main id="main-content"', 1)
    skip_target = 'main-content' if '<main' in html else 'page-content'
    authenticated = 'data-interface-shell=' in html
    body_class = 'mf-v2 ui-authenticated' if authenticated else 'mf-v2'
    suite_attribute = ' data-design-suite' if authenticated else ''
    endpoint = request.endpoint or ''
    scenery_layout = ('access' if endpoint in ('forgot_password', 'reset_password_page', 'confirm_email_page')
                      else 'auth' if endpoint in ('login', 'register', 'teacher_login', 'teacher_register')
                      else 'workspace')
    scenery_context = ('together' if endpoint in ('learning_groups_page', 'learning_group_page', 'teams_directory', 'project_team')
                       else 'review' if endpoint.startswith('teacher_') or
                       ('data-interface-shell="teacher"' in html) else 'workshop')
    auth_assets = ('<link rel="stylesheet" href="/static/auth.css?v=20261123-login-orbits">'
                   f'<script src="/static/auth.js?v={APPEARANCE_VERSION}" defer></script>'
                   if 'class="auth-page ' in html else '')
    if 'id="orb-entry"' in html:
        auth_assets += ('<link rel="stylesheet" href="/static/orb-entry.css">'
                        '<script src="/static/orb-entry.js" defer></script>')
    work_assets = '<link rel="stylesheet" href="/static/work-screens.css?v=20261106-work">' if 'data-work-screens=' in html else ''
    dashboard_script = ('<script src="/static/dashboard.js?v=20261106-work" defer></script>'
                        if 'id="project-create"' in html and 'data-suite-dashboard' not in html else '')
    guard_script = '<script src="/static/form-guard.js?v=20261209-drafts" defer></script>' if ' data-guard-draft ' in html else ''
    if ' data-stage-draft=' in html:
        guard_script += '<script src="/static/stage-upload.js?v=1" defer></script>'
    shell_scripts = ('<script src="/static/navigation.js?v=20261017-fixes" defer></script>'
                     '<script src="/static/interface.js?v=20261115-panel" defer></script>'
                     + guard_script
                     + '<script src="/static/design-suite.js?v=20261204-navigation" defer></script>') if authenticated else guard_script
    workspace_styles = (f'<link rel="stylesheet" href="/static/notifications.css?v={APPEARANCE_VERSION}">'
                        '<link rel="stylesheet" href="/static/deadlines.css?v=20261118-home-settings">'
                        if authenticated else '')
    return ('<!doctype html><html lang="ru" data-theme="dark"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{escape(title) if title is not None else document_title(html)}</title>'
            f'<meta name="csrf-token" content="{escape(csrf_token(), quote=True)}">'
        + appearance_assets() +
        f'<link rel="stylesheet" href="/static/mflow-theme.css?v={APPEARANCE_VERSION}">'
        '<link rel="stylesheet" href="/static/mobile.css?v=20261006-scrollbar">'
        '<link rel="stylesheet" href="/static/motion.css?v=20261005-controls">'
        '<link rel="stylesheet" href="/static/controls.css?v=20261006-csrf">'
        '<script src="/static/motion.js?v=20261005-controls" defer></script>'
        '<link rel="stylesheet" href="/static/product-design.css?v=20261118-home-settings">'
        '<link rel="stylesheet" href="/static/graphics.css?v=20261015">'
        + workspace_styles +
        '<link rel="stylesheet" href="/static/navigation.css?v=20261123-classroom">'
        f'<link rel="stylesheet" href="/static/icon-symbols.css?v={APPEARANCE_VERSION}">'
        f'<link rel="stylesheet" href="/static/components.css?v={APPEARANCE_VERSION}">'
        '<link rel="stylesheet" href="/static/interface.css?v=20261209-workspace">'
        + ('<link rel="stylesheet" href="/static/design-suite.css?v=20261115-card-art">' if authenticated else '')
            + work_assets + dashboard_script + shell_scripts + auth_assets +
            f'</head><body id="page-content" class="{body_class}"{suite_attribute} data-interface-v3 data-scenery="{scenery_context}" data-scenery-layout="{scenery_layout}" data-design-page="{escape(endpoint, quote=True)}">'
            + f'<a class="skip-link" href="#{skip_target}">К содержимому</a>' + html
            + '</body></html>')


DATABASE_SETTINGS = DatabaseSettings.from_environment(app.root_path)
DATABASE_PATH = DATABASE_SETTINGS.path


# =========================================================
# DATABASE
# =========================================================

def get_db():
    return connect_database(DATABASE_SETTINGS)


@app.route('/health', methods=['GET'])
def health():
    """Readiness only: no user table reads or connection details."""
    try:
        with closing(get_db()) as conn:
            available = conn.execute('SELECT 1').fetchone()[0] == 1
    except DATABASE_ERRORS:
        available = False
    response = jsonify(status='ok' if available else 'unavailable')
    response.status_code = 200 if available else 503
    response.headers['Cache-Control'] = 'no-store'
    return response


def valid_database_id(value):
    return type(value) is int and 0 < value <= 9223372036854775807


@app.before_request
def validate_route_ids():
    if any(type(value) is int and not valid_database_id(value)
           for value in (request.view_args or {}).values()):
        if request.is_json:
            return jsonify(success=False, error="Некорректный номер записи."), 400
        return render_error_page("Некорректный адрес", "Проверьте номер проекта или задачи в адресе.", 400)


def prepare_database():
    conn = connect_database(initialization_settings(DATABASE_SETTINGS))
    try:
        _prepare_database(conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _prepare_database(conn):

    if isinstance(conn, PostgresConnection):
        # Serialize startup DDL across gunicorn workers in the same transaction.
        conn.execute("SELECT pg_advisory_xact_lock(?)", (674930210,))

    execute_schema_script(conn,
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('teacher', 'student'))
        );

        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            owner_id INTEGER,
            FOREIGN KEY (owner_id) REFERENCES users (id)
        );

        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            done INTEGER NOT NULL DEFAULT 0,
            deadline TEXT,
            status TEXT NOT NULL DEFAULT 'todo',
            priority TEXT NOT NULL DEFAULT 'normal',
            assignee_id INTEGER,
            FOREIGN KEY (project_id) REFERENCES projects (id),
            FOREIGN KEY (assignee_id) REFERENCES users (id)
        );

        CREATE TABLE IF NOT EXISTS project_members (
            project_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            PRIMARY KEY (project_id, user_id),
            FOREIGN KEY (project_id) REFERENCES projects (id),
            FOREIGN KEY (user_id) REFERENCES users (id)
        );

        CREATE TABLE IF NOT EXISTS task_updates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            body TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (CAST(CURRENT_TIMESTAMP AS TEXT)),
            FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users (id)
        );

        CREATE TABLE IF NOT EXISTS project_assessments (
            project_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            teacher_id INTEGER NOT NULL,
            student_name TEXT NOT NULL,
            rubric_version TEXT NOT NULL,
            scores_json TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            state TEXT NOT NULL CHECK(state IN ('draft', 'published')),
            updated_at TEXT NOT NULL DEFAULT (CAST(CURRENT_TIMESTAMP AS TEXT)),
            PRIMARY KEY (project_id, student_id, teacher_id),
            FOREIGN KEY (project_id) REFERENCES projects(id),
            FOREIGN KEY (student_id) REFERENCES users(id),
            FOREIGN KEY (teacher_id) REFERENCES users(id)
        );
        """
    )

    initialize_stages(conn)
    initialize_teamwork(conn)
    initialize_defenses(conn)
    initialize_preparation(conn)
    initialize_history(conn)
    initialize_attachments(conn)
    material_notes.initialize(conn)
    project_criteria.initialize(conn)
    project_passport.initialize(conn)
    submission_analysis.initialize_analysis(conn)
    initialize_notifications(conn)
    initialize_auth(conn)
    account_mail.initialize_mail(conn)
    initialize_supervision(conn)
    initialize_groups(conn)
    assignments.initialize_assignments(conn)
    class_analysis.initialize(conn)

    project_columns = table_columns(conn, "projects")

    if "owner_id" not in project_columns:
        conn.execute("ALTER TABLE projects ADD COLUMN owner_id INTEGER")

    column_names = table_columns(conn, "tasks")
    initialize_task_board(conn)

    if "status" not in column_names:

        conn.execute(
            """
            ALTER TABLE tasks
            ADD COLUMN status TEXT NOT NULL DEFAULT 'todo'
            """
        )

        conn.execute(
            """
            UPDATE tasks
            SET status = 'done'
            WHERE done = 1
            """
        )

    if "priority" not in column_names:

        conn.execute(
            """
            ALTER TABLE tasks
            ADD COLUMN priority TEXT NOT NULL DEFAULT 'normal'
            """
        )

    if "assignee_id" not in column_names:

        conn.execute(
            """
            ALTER TABLE tasks
            ADD COLUMN assignee_id INTEGER
            """
        )

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_tasks_project_assignee
        ON tasks(project_id, assignee_id)
        """
    )

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_project_members_user
        ON project_members(user_id)
        """
    )

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_task_updates_task_created
        ON task_updates(task_id, created_at DESC)
        """
    )

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_task_updates_task_id
        ON task_updates(task_id, id DESC)
    """)

    # Startup account creation obeys the same lock/name policy as registration.
    if isinstance(conn, PostgresConnection) or not conn.in_transaction:
        begin_auth_write(conn)
    if os.environ.get("M_FLOW_DEBUG") == "1":
        for username, role in (("milosh", "student"), ("uchitel", "teacher")):
            if name_taken(conn, username):
                continue
            conn.execute(
                """
                INSERT INTO users (username, password, role)
                VALUES (?, ?, ?)
                ON CONFLICT(username) DO NOTHING
                """,
                (username, generate_password_hash("1234"), role)
            )

    # Учитель для рабочего сайта: создаётся из переменных окружения.
    teacher_name = os.environ.get("M_FLOW_TEACHER_USER", "").strip()
    teacher_password = os.environ.get("M_FLOW_TEACHER_PASSWORD", "")

    if (teacher_name and len(teacher_password) >= 8
            and not name_taken(conn, teacher_name)):
        conn.execute(
            """
            INSERT INTO users (username, password, role)
            VALUES (?, ?, 'teacher')
            ON CONFLICT(username) DO NOTHING
            """,
            (teacher_name, generate_password_hash(teacher_password))
        )

prepare_database()


@app.errorhandler(DatabaseUnavailable)
def database_unavailable(error):
    message = "База данных временно недоступна. Повторите попытку позже; новая локальная база не создаётся."
    if request.is_json:
        return jsonify(success=False, error=message), 503
    return render_error_page("База данных недоступна", message, 503)


# =========================================================
# AUTH
# =========================================================

def login_required(func):

    @wraps(func)
    def wrapper(*args, **kwargs):

        if "user_id" not in session or get_current_user() is None:
            session.clear()
            if request.is_json:
                return jsonify(success=False, error="Сессия завершена. Войдите в аккаунт заново."), 401
            return redirect("/teacher/login" if request.path.startswith("/teacher") else "/login")

        return func(*args, **kwargs)

    return wrapper


def get_current_user():

    if "user_id" not in session or not isinstance(session.get('auth_token'), str):
        return None

    # Cache only within this request, never across accounts or requests.
    user_id = session["user_id"]
    if (has_request_context() and getattr(g, "current_user_id", None) == user_id
            and getattr(g, 'current_user_auth_token', None) == session['auth_token']):
        return g.current_user

    with closing(get_db()) as conn:
        user = conn.execute(
            """
            SELECT id, username, role
            FROM users
            WHERE id = ? AND EXISTS (SELECT 1 FROM auth_sessions s
                WHERE s.user_id=users.id AND s.token_hash=? AND s.expires>?)
            """,
            (session["user_id"], fingerprint(SECRET_KEY, 'session', session['auth_token']), int(time.time()))
        ).fetchone()

    if has_request_context():
        g.current_user_id = user_id
        g.current_user_auth_token = session['auth_token']
        g.current_user = user

    return user


# =========================================================
# PROJECT ACCESS
# =========================================================

def user_has_project_access(project_id):

    user = get_current_user()

    if user is None:
        return False

    conn = get_db()

    project = conn.execute(
        """
        SELECT id
        FROM projects
        WHERE id = ?
        AND (
            owner_id = ?
            OR EXISTS (
                SELECT 1
                FROM project_members
                WHERE project_members.project_id = projects.id
                AND project_members.user_id = ?
            )
        )
        """,
        (
            project_id,
            user["id"],
            user["id"]
        )
    ).fetchone()

    conn.close()

    return project is not None


def is_project_owner(project_id):
    """Only student owners manage projects; legacy teacher ownership is read-only."""

    user = get_current_user()

    if user is None or user['role'] != 'student':
        return False

    conn = get_db()

    project = conn.execute(
        """
        SELECT id
        FROM projects
        WHERE id = ?
        AND owner_id = ?
        """,
        (
            project_id,
            user["id"]
        )
    ).fetchone()

    conn.close()

    return project is not None


# =========================================================
# PROJECTS
# =========================================================

def get_projects(with_counts=False, *, connection=None, today=None):

    user = get_current_user()

    if user is None:
        return []

    columns = ""
    join = ""
    params = [user["id"], user["id"]]
    if with_counts:
        columns = """, COUNT(t.id) AS total,
            COALESCE(SUM(CASE WHEN t.status='done' THEN 1 ELSE 0 END), 0) AS done,
            COALESCE(SUM(CASE WHEN t.status='progress' THEN 1 ELSE 0 END), 0) AS active,
            0 AS overdue"""
        join = "LEFT JOIN tasks t ON t.project_id=projects.id"
    with (closing(get_db()) if connection is None else nullcontext(connection)) as conn:
        projects = conn.execute(f"""
            SELECT projects.id, projects.name {columns}
            FROM projects {join}
            WHERE projects.owner_id=? OR EXISTS (
                SELECT 1 FROM project_members m
                WHERE m.project_id=projects.id AND m.user_id=?
            )
            GROUP BY projects.id ORDER BY projects.id DESC
            """, params).fetchall()

        if with_counts and projects:
            # Read deadlines in one batch. Legacy text may not be a calendar date.
            today = today or business_today()
            projects = [dict(row, deadlines=[]) for row in projects]
            by_id = {row['id']: row for row in projects}
            dated_tasks = conn.execute("""SELECT t.id,t.project_id,t.title,t.status,t.deadline,t.assignee_id
                FROM tasks t JOIN projects p ON p.id=t.project_id
                WHERE t.status!='done' AND t.deadline IS NOT NULL AND t.deadline!=''
                AND (p.owner_id=? OR EXISTS (SELECT 1 FROM project_members m WHERE m.project_id=p.id AND m.user_id=?))""",
                (user['id'], user['id']))
            for row in dated_tasks:
                info = deadline_info(row['deadline'], row['status'], today)
                project = by_id.get(row['project_id'])
                if project is None or not info['active']:
                    continue
                project['overdue'] += info['state'] == 'overdue'
                if row['assignee_id'] in (None, user['id']):
                    project['deadlines'].append(dict(row, deadline_info=info))

    return projects


def is_valid_date(value):

    if not value:
        return True

    return parse_deadline(value) is not None


def add_project(name):

    user = get_current_user()

    if user is None:
        return None

    conn = get_db()

    project_id = insert_id(conn,
        """
        INSERT INTO projects
        (name, owner_id)
        VALUES (?, ?)
        """,
        (
            name,
            user["id"]
        )
    )

    conn.execute(
        """
        INSERT INTO project_members
        (project_id, user_id)
        VALUES (?, ?)
        ON CONFLICT(project_id, user_id) DO NOTHING
        """,
        (
            project_id,
            user["id"]
        )
    )

    conn.commit()
    conn.close()

    return project_id


def get_project_details(project_id, *, connection=None, workspace=False):

    user = get_current_user()

    if user is None:
        return None

    columns = """, COALESCE(d.state,'draft') AS defense_state, COALESCE(d.revision,0) AS defense_revision,
                 COALESCE(d.teacher_comment,'') AS defense_comment, plan.goal""" if workspace else ''
    joins = '''LEFT JOIN project_defenses d ON d.project_id=projects.id
               LEFT JOIN project_defense_plans plan ON plan.project_id=projects.id''' if workspace else ''
    with (closing(get_db()) if connection is None else nullcontext(connection)) as conn:
        return conn.execute(f"""
            SELECT projects.id, projects.name, projects.owner_id{columns}
            FROM projects
            {joins}
            WHERE projects.id = ?
            AND (
                projects.owner_id = ?
                OR EXISTS (
                    SELECT 1
                    FROM project_members
                    WHERE project_members.project_id = projects.id
                    AND project_members.user_id = ?
                )
            )
            """, (project_id, user["id"], user["id"])).fetchone()


def get_project_name(project_id):
    project = get_project_details(project_id)
    return project['name'] if project is not None else None


# =========================================================
# TASKS
# =========================================================

def get_tasks(project_id, *, connection=None):
    with (closing(get_db()) if connection is None else nullcontext(connection)) as conn:
        return conn.execute("""
            SELECT tasks.id, tasks.title, tasks.done, tasks.deadline, tasks.status, tasks.priority,
                   tasks.assignee_id, tasks.description, tasks.stage_number, users.username AS assignee_name
            FROM tasks LEFT JOIN users ON users.id = tasks.assignee_id
            WHERE tasks.project_id = ?
            ORDER BY CASE priority
                WHEN 'urgent' THEN 1
                WHEN 'high' THEN 2
                WHEN 'normal' THEN 3
                WHEN 'low' THEN 4
                ELSE 5
            END, tasks.id
            """, (project_id,)).fetchall()


def add_task(project_id, title, deadline, priority, assignee_id, description='', stage_number=None):
    user = get_current_user()
    conn = get_db()
    try:
        begin_project_write(conn, project_id)
        owned = conn.execute('SELECT owner_id FROM projects WHERE id=?', (project_id,)).fetchone()
        if user['role'] != 'student' or owned is None or owned['owner_id'] != user['id']:
            raise ValueError('Владелец проекта изменился. Обновите страницу.')
        if priority not in ('low','normal','high','urgent'):
            priority = 'normal'
        if assignee_id is not None and (not valid_database_id(assignee_id) or not conn.execute(
                "SELECT 1 FROM project_members m JOIN users u ON u.id=m.user_id WHERE m.project_id=? AND u.id=? AND u.role='student'",
                (project_id,assignee_id)).fetchone()):
            assignee_id = None
        task_id = insert_id(conn, "INSERT INTO tasks(project_id,title,deadline,done,status,priority,assignee_id,description,stage_number) VALUES(?,?,?,0,'todo',?,?,?,?)",
                            (project_id,title,deadline or None,priority,assignee_id,description,stage_number))
        conn.commit()
        return task_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def delete_task(project_id, task_id):
    conn = get_db()
    try:
        # Reports use the same project lock: deletion cannot race a new report.
        begin_project_write(conn, project_id)
        removed = conn.execute('''DELETE FROM tasks WHERE id=? AND project_id=?
            AND NOT EXISTS (SELECT 1 FROM task_updates WHERE task_id=tasks.id)''', (task_id, project_id))
        conn.commit()
        return bool(removed.rowcount)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def add_task_update(project_id, task_id, user_id, body):
    conn = get_db()
    try:
        begin_project_write(conn, project_id)
        task = conn.execute('SELECT id FROM tasks WHERE id=? AND project_id=? AND assignee_id=?',
                            (task_id, project_id, user_id)).fetchone()
        if task is None:
            conn.rollback()
            return False
        # An identical repeat of the latest report is not a new report.
        previous = conn.execute('SELECT user_id,body FROM task_updates WHERE task_id=? ORDER BY id DESC LIMIT 1',
                                (task_id,)).fetchone()
        if previous and previous['user_id'] == user_id and previous['body'] == body:
            conn.rollback()
            return True
        update_id = insert_id(conn, 'INSERT INTO task_updates(task_id,user_id,body) VALUES(?,?,?)',
                              (task_id, user_id, body))
        notify_project(conn, project_id, 'teacher', f'report:{update_id}',
                       'Новый отчёт по задаче', '', f'/project/{project_id}#task-{task_id}')
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_task_update_history(project_id, *, connection=None):
    with (closing(get_db()) if connection is None else nullcontext(connection)) as conn:
        rows = conn.execute("""
            SELECT task_updates.task_id, task_updates.body,
                   task_updates.created_at, users.username
            FROM task_updates
            JOIN tasks ON tasks.id = task_updates.task_id
            JOIN users ON users.id = task_updates.user_id
            WHERE tasks.project_id = ?
            ORDER BY task_updates.id DESC
            """, (project_id,)).fetchall()

    history = {}
    for row in rows:
        history.setdefault(row["task_id"], []).append(row)

    return history


def update_task_status(
    project_id,
    task_id,
    status
):

    allowed_statuses = {
        "todo",
        "progress",
        "done"
    }

    if not isinstance(status, str) or status not in allowed_statuses:
        return False

    conn = get_db()

    task = conn.execute(
        """
        SELECT id
        FROM tasks
        WHERE id = ?
        AND project_id = ?
        """,
        (
            task_id,
            project_id
        )
    ).fetchone()

    if task is None:

        conn.close()
        return False

    done = 1 if status == "done" else 0

    conn.execute(
        """
        UPDATE tasks
        SET status = ?,
            done = ?
        WHERE id = ?
        AND project_id = ?
        """,
        (
            status,
            done,
            task_id,
            project_id
        )
    )

    conn.commit()
    conn.close()

    return True


def user_can_update_task(project_id, task_id):

    user = get_current_user()

    if user is None or user['role'] != 'student':
        return False

    conn = get_db()

    task = conn.execute(
        """
        SELECT tasks.id
        FROM tasks
        JOIN projects ON projects.id = tasks.project_id
        WHERE tasks.id = ?
        AND tasks.project_id = ?
        AND (
            projects.owner_id = ?
            OR tasks.assignee_id = ?
        )
        """,
        (task_id, project_id, user["id"], user["id"])
    ).fetchone()

    conn.close()

    return task is not None


def update_task_priority(
    project_id,
    task_id,
    priority
):

    allowed_priorities = {
        "low",
        "normal",
        "high",
        "urgent"
    }

    if not isinstance(priority, str) or priority not in allowed_priorities:
        return False

    conn = get_db()

    task = conn.execute(
        """
        SELECT id
        FROM tasks
        WHERE id = ?
        AND project_id = ?
        """,
        (
            task_id,
            project_id
        )
    ).fetchone()

    if task is None:

        conn.close()
        return False

    conn.execute(
        """
        UPDATE tasks
        SET priority = ?
        WHERE id = ?
        AND project_id = ?
        """,
        (
            priority,
            task_id,
            project_id
        )
    )

    conn.commit()
    conn.close()

    return True


# =========================================================
# MEMBERS
# =========================================================

def get_project_members(project_id, *, connection=None):
    with (closing(get_db()) if connection is None else nullcontext(connection)) as conn:
        return conn.execute("""
            SELECT users.id, users.username, users.role
            FROM users
            WHERE users.id = (SELECT owner_id FROM projects WHERE id = ?)
            OR EXISTS (SELECT 1 FROM project_members m WHERE m.project_id = ? AND m.user_id = users.id)
            ORDER BY CASE WHEN users.role = 'teacher' THEN 0 ELSE 1 END, users.username
            """, (project_id, project_id)).fetchall()


def get_student_progress(project_id):

    conn = get_db()

    students = conn.execute(
        """
        SELECT
            users.id,
            users.username,
            COUNT(tasks.id) AS task_count,
            COALESCE(SUM(CASE WHEN tasks.status = 'done' THEN 1 ELSE 0 END), 0)
                AS completed_count
        FROM project_members
        JOIN users
            ON users.id = project_members.user_id
        LEFT JOIN tasks
            ON tasks.project_id = project_members.project_id
            AND tasks.assignee_id = users.id
        WHERE project_members.project_id = ?
        AND users.role = 'student'
        GROUP BY users.id, users.username
        ORDER BY users.username
        """,
        (project_id,)
    ).fetchall()

    conn.close()

    return students


# =========================================================
# STYLE + JAVASCRIPT
# =========================================================

PAGE_STYLE = '<script src="/static/kanban.js?v=20261031-tasks" defer></script>'


# =========================================================
# LOGIN
# =========================================================

def teacher_registration_code():
    code = app.config.get('TEACHER_REGISTRATION_CODE', '')
    # Empty or misconfigured enrollment fails closed without breaking logins.
    return code if isinstance(code, str) and 24 <= len(code) <= 256 and code == code.strip() else ''


def render_auth_page(mode, error=None, role="student", field=None, *, login_hint='', switch_role=False):
    is_login = mode == "login"
    is_teacher = role == "teacher"
    prefix = "/teacher" if is_teacher else ""
    student_url = f'/{mode}'
    teacher_url = f'/teacher/{mode}'
    username = escape(request.form.get("username", login_hint)[:30])

    def field_attributes(name, hint=None):
        described = [hint] if hint else []
        invalid = bool(error and field == name)
        if invalid:
            described.append(f'auth-{name}-error')
        return ((' aria-invalid="true"' if invalid else '')
                + (f' aria-describedby="{" ".join(described)}"' if described else ''))

    def field_error(name):
        return (f'<p class="auth-field-error" id="auth-{name}-error" role="alert">{escape(error)}</p>'
                if error and field == name else '')

    def password_control(name, autocomplete, repeat=False):
        input_id = 'auth-repeat-password' if repeat else 'auth-password'
        label = 'Повторите пароль' if repeat else ('Пароль' if is_login else 'Придумайте пароль')
        limits = ' minlength="8" maxlength="256"' if not is_login else ''
        hint = 'auth-password-hint' if not is_login and not repeat else None
        label_html = f'<label for="{input_id}">{label}</label>'
        if is_login and not repeat:
            label_html = f'<div class="auth-label-row">{label_html}<a href="/forgot-password">Забыли пароль?</a></div>'
        return f'''
            <div class="access-field">{label_html}
            <div class="auth-password-control">
                <input id="{input_id}" name="{name}" type="password" autocomplete="{autocomplete}"{limits}{field_attributes(name, hint)} required>
                <button class="auth-password-toggle" type="button" aria-controls="{input_id}" aria-pressed="false" aria-label="Показать {"повтор пароля" if repeat else "пароль"}" hidden>Показать</button>
            </div>
            {field_error(name)}
            {'<small class="auth-hint" id="auth-password-hint">От 8 до 256 символов</small>' if not is_login and not repeat else ''}</div>
        '''

    error_title = 'Не удалось войти' if is_login else 'Не удалось создать аккаунт'
    role_link = ''
    if switch_role:
        target, label = (student_url, 'Перейти ко входу ученика') if is_teacher else (teacher_url, 'Перейти ко входу учителя')
        role_link = f'<a href="{target}">{label}</a>'
    error_html = (f'<div class="error auth-error" role="alert" tabindex="-1"><strong>{error_title}</strong><p>{escape(error)}</p>{role_link}</div>'
                  if error and not field else '')

    if is_login:
        form_fields = f"""
            <div class="access-field"><label for="auth-username">Логин</label>
            <input id="auth-username" name="username" value="{username}" autocomplete="username" autocapitalize="none" spellcheck="false" maxlength="30"{field_attributes('username')} required>
            {field_error('username')}</div>
            {password_control('password', 'current-password')}
            {error_html}
        """
        submit_label = "Попробовать снова" if error else "Войти"
    else:
        form_fields = f"""
            <div class="access-field"><label for="auth-username">Придумайте логин</label>
            <input id="auth-username" name="username" value="{username}" minlength="3" maxlength="30" autocomplete="username" autocapitalize="none" spellcheck="false"{field_attributes('username', 'auth-username-hint')} required>
            <small class="auth-hint" id="auth-username-hint">От 3 до 30 символов</small>
            {field_error('username')}</div>
            {password_control('password', 'new-password')}
            {password_control('repeat_password', 'new-password', repeat=True)}
        """
        submit_label = "Создать аккаунт"
        if is_teacher:
            form_fields = f'''<div class="access-field access-teacher-code"><label for="auth-teacher-code">Код регистрации учителя</label>
                <input id="auth-teacher-code" type="password" name="teacher_code" autocomplete="off" maxlength="256"{field_attributes('teacher_code', 'auth-teacher-code-hint')} required>
                <small class="auth-hint" id="auth-teacher-code-hint">Получите код лично у организатора M-Flow. Это не код подключения проекта.</small>{field_error('teacher_code')}</div>''' + form_fields
    pending_label = 'Входим…' if is_login else 'Создаём аккаунт…'
    switch_text = 'Нет аккаунта?' if is_login else 'Уже есть аккаунт?'
    switch_mode = 'register' if is_login else 'login'
    switch_label = 'Зарегистрироваться' if is_login else 'Войти'
    auth_form = f'''<form method="post" class="access-form">{csrf_input()}{form_fields}<button type="submit" class="auth-submit" data-ui-icon="arrow" data-pending-label="{pending_label}">{submit_label}</button></form><p class="auth-submit-status" role="status" aria-live="polite"></p>'''
    if is_teacher and not is_login and not teacher_registration_code():
        auth_form = '<p class="auth-intro">Регистрация учителей пока закрыта. За доступом обратитесь к организатору M-Flow.</p>'

    if is_login:
        html = render_template('orb_entry.html', role=role, prefix=prefix, form=auth_form,
                               header=access_header(f'{prefix}/login', show_theme=False),
                               footer=access_footer())
        return render_page(html, title="Вход — M-Flow")
    return render_page(
        f"""
        <div class="auth-page access-page auth-role-{role} auth-mode-{mode}">
            {access_header(f'{prefix}/login', show_theme=False)}
            <div class="auth-card">
                <main class="auth-form-side">
                    <div class="auth-form-inner">
                    <h1>{"Войти в M-Flow" if is_login else "Создать аккаунт"}</h1>
                    <nav class="auth-role-switch" aria-label="Выбор роли">
                        <a href="{student_url}" class="{"active" if not is_teacher else ""}" {"aria-current='page'" if not is_teacher else ""}>Я ученик</a>
                        <a href="{teacher_url}" class="{"active" if is_teacher else ""}" {"aria-current='page'" if is_teacher else ""}>Я учитель</a>
                    </nav>
                    {error_html}
                    {auth_form}
                    <p class="auth-footer">{switch_text} <a href="{prefix}/{switch_mode}">{switch_label}</a></p>
                    </div>
                </main>
            </div>
            {access_footer()}
        </div>
        """, title="Вход — M-Flow" if is_login else "Регистрация — M-Flow"
    )


def auth_wait(mode, role, seconds):
    seconds = max(1, int(seconds))
    return (render_auth_page(mode, error=f'Слишком много попыток. Повторите через {seconds} сек.', role=role),
            429, {'Retry-After': str(seconds)})


def auth_attempt(action, username):
    if 'auth_browser' not in session:
        session['auth_browser'] = secrets.token_urlsafe(24)
    source = client_source(request.remote_addr, request.headers.get('X-Forwarded-For', ''), TRUSTED_AUTH_PROXIES)
    return reserve_attempt(get_db, SECRET_KEY, action, name_key(username), source, session['auth_browser'])


def establish_session(user_id, token):
    browser = session.get('auth_browser')
    session.clear()
    if isinstance(browser, str):
        session['auth_browser'] = browser
    session['user_id'] = user_id
    session['auth_token'] = token
    csrf_token()


def login_for_role(role):
    hint = session.pop('login_role_hint', {})
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        retry, soft_retry = auth_attempt('login', username)
        if retry:
            return auth_wait('login', role, retry)

        with closing(get_db()) as conn:
            user = login_user(conn, username if len(username) <= 256 else '')
        valid_password = check_password_hash(user['password'] if user else DUMMY_PASSWORD_HASH,
                                             password if len(password) <= 256 else '')
        if user is None or not valid_password or len(password) > 256:
            if soft_retry:
                return auth_wait('login', role, soft_retry)
            return render_auth_page("login", error="Неверный логин или пароль.", role=role)

        if user["role"] != role:
            role_name = "учителя" if user["role"] == "teacher" else "ученика"
            session['login_role_hint'] = {'role': user['role'], 'username': username[:30]}
            return render_auth_page(
                "login", error=f'Это аккаунт {role_name}.', role=role, switch_role=True
            )

        token = new_session(get_db, SECRET_KEY, user['id'], session.get('auth_token'), expected_password=user['password'])
        if token is None:
            return render_auth_page('login', error='Неверный логин или пароль.', role=role)
        establish_session(user['id'], token)
        return redirect("/teacher" if user["role"] == "teacher" else "/")

    return render_auth_page("login", role=role, login_hint=hint.get('username', '') if hint.get('role') == role else '')


def register_for_role(role):
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        repeat_password = request.form.get("repeat_password", "")
        retry, _ = auth_attempt('register', username)
        if retry:
            return auth_wait('register', role, retry)

        if role == 'teacher':
            expected = teacher_registration_code()
            supplied = request.form.get('teacher_code', '')
            if not expected:
                return render_auth_page('register', error='Регистрация учителей закрыта.', role=role), 403
            if (not supplied or len(supplied) > 256
                    or not secrets.compare_digest(expected.encode('utf-8'), supplied.encode('utf-8'))):
                return render_auth_page('register', error='Укажите действующий код регистрации от организатора.', role=role, field='teacher_code'), 400

        if not username or not password:
            return render_auth_page("register", error="Заполните все поля.", role=role)

        if len(username) < 3 or len(username) > 30:
            return render_auth_page("register", error="Логин должен быть от 3 до 30 символов.", role=role, field="username")

        if not 8 <= len(password) <= 256:
            return render_auth_page("register", error="Пароль должен быть от 8 до 256 символов.", role=role, field="password")

        if password != repeat_password:
            return render_auth_page("register", error="Пароли не совпадают.", role=role, field="repeat_password")

        password_hash = generate_password_hash(password)
        with closing(get_db()) as conn:
            try:
                begin_auth_write(conn)
                if name_taken(conn, username):
                    return render_auth_page("register", error="Такой логин уже занят. Выберите другой или войдите в существующий аккаунт.", role=role, field="username")
                new_user_id = insert_id(conn,
                    'INSERT INTO users (username, password, role) VALUES (?, ?, ?)',
                    (username, password_hash, role))
                token = new_session(get_db, SECRET_KEY, new_user_id, session.get('auth_token'), connection=conn)
                conn.commit()
            except INTEGRITY_ERRORS:
                conn.rollback()
                return render_auth_page('register', error='Такой логин уже занят.', role=role, field='username')
            except DATABASE_ERRORS:
                conn.rollback()
                raise DatabaseUnavailable('Регистрация временно недоступна. Повторите попытку позже.') from None

        establish_session(new_user_id, token)
        if app.config['MAIL_SETTINGS']:
            flash('Для восстановления доступа добавьте и подтвердите почту в профиле: «Почта и восстановление».')
        return redirect("/teacher" if role == "teacher" else "/")

    return render_auth_page("register", role=role)


@app.route("/login", methods=["GET", "POST"])
def login():
    return login_for_role("student")


@app.route("/register", methods=["GET", "POST"])
def register():
    return register_for_role("student")


@app.route("/teacher/login", methods=["GET", "POST"])
def teacher_login():
    return login_for_role("teacher")


@app.route("/teacher/register", methods=["GET", "POST"])
def teacher_register():
    return register_for_role("teacher")


@app.route('/data')
def data_notice_page():
    user = get_current_user()
    header = render_header(user) if user else access_header()
    body = render_data_notice(os.environ.get('M_FLOW_OPERATOR_NAME', ''), os.environ.get('M_FLOW_SUPPORT_EMAIL', ''))
    return render_page(PAGE_STYLE + f'<div class="container">{header}<main class="team-page">{body}</main></div>', title='Данные и помощь · M-Flow')


def mail_limit(identity, purpose):
    if 'auth_browser' not in session:
        session['auth_browser'] = secrets.token_urlsafe(24)
    source = client_source(request.remote_addr, request.headers.get('X-Forwarded-For', ''), TRUSTED_AUTH_PROXIES)
    return account_mail.reserve_mail(get_db, SECRET_KEY, identity, source, session['auth_browser'], purpose)


def mail_response(title, intro, fields, button, error='', notice='', token_form=False, ready=True, status=200, state='form', login_url='/login'):
    html = mail_form(title, intro, fields, csrf_token(), button, error, notice, token_form, ready, state, login_url)
    response = app.make_response((render_page(html, title=title + ' · M-Flow'), status))
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    settings = app.config['MAIL_SETTINGS']
    notice, error, status = '', '', 200
    if not settings:
        notice = 'Восстановление по почте пока не подключено. Если вы вошли на другом устройстве, смените пароль в профиле; иначе обратитесь к организатору M-Flow.'
        status = 503 if request.method == 'POST' else 200
    elif request.method == 'POST':
        try:
            address = account_mail.normalize_email(request.form.get('email', ''))
            username = request.form.get('username', '').strip()
            if not 1 <= len(username) <= 30:
                raise ValueError('Укажите логин вашего аккаунта.')
            retry = mail_limit(address, 'reset-mail')
            if retry:
                response = mail_response('Восстановить доступ', 'Используйте заранее подтверждённую почту.', '', '',
                                         error=f'Слишком много запросов. Повторите через {retry} сек.', ready=False, status=429, state='throttled')
                response.headers['Retry-After'] = str(retry)
                return response
            account_mail.schedule_reset(get_db, SECRET_KEY, settings, app.config['MAIL_DISPATCHER'], username, address)
            notice = account_mail.GENERIC_REQUEST
        except ValueError as exc:
            error, status = str(exc), 400
    name_value = escape(request.form.get('username', '')[:30], quote=True) if error else ''
    email_value = escape(request.form.get('email', '')[:254], quote=True) if error else ''
    fields = f'''<div class="access-field"><label for="recover-name">Логин</label><input id="recover-name" name="username" autocomplete="username" autocapitalize="none" spellcheck="false" maxlength="30" value="{name_value}" required></div>
        <div class="access-field"><label for="recover-email">Подтверждённая почта</label><input id="recover-email" name="email" type="email" autocomplete="email" maxlength="254" value="{email_value}" required></div>'''
    return mail_response('Восстановить доступ', 'Ссылка придёт только на почту, которую вы заранее подтвердили в профиле.', fields,
                         'Отправить ссылку', error, notice, ready=bool(settings), status=status,
                         state='unavailable' if not settings else 'sent' if notice else 'form')


@app.route('/reset-password', methods=['GET', 'POST'])
def reset_password_page():
    error, status = '', 200
    raw = request.form.get('token', '') if request.method == 'POST' else ''
    if request.method == 'POST':
        retry = mail_limit(fingerprint(SECRET_KEY, 'reset-input', raw[:256]), 'reset-token')
        if retry:
            error, status = f'Слишком много попыток. Повторите через {retry} сек.', 429
        else:
            try:
                result = account_mail.reset_password(get_db, SECRET_KEY, raw, request.form.get('password', ''), request.form.get('repeat_password', ''))
                if session.get('user_id') == result['id']:
                    session.clear()
                settings = app.config['MAIL_SETTINGS']
                if settings and result['email']:
                    try:
                        app.config['MAIL_DISPATCHER'].submit(lambda send: send(settings, result['email'], 'Пароль M-Flow изменён',
                            f'Аккаунт: {result["display_name"]}\nПароль вашего аккаунта M-Flow изменён. Все прежние сеансы завершены. Если это сделали не вы, снова запросите восстановление доступа.'))
                    except DatabaseUnavailable:
                        app.logger.warning('Password reset notice could not be queued; details omitted.')
                return mail_response('Пароль изменён', 'Все прежние сеансы завершены. Войдите с новым паролем через обычную форму.', '', '', ready=False, login_url='/teacher/login' if result['role'] == 'teacher' else '/login')
            except ValueError as exc:
                error, status = str(exc), 400
    fields = token_field(raw if account_mail.TOKEN.fullmatch(raw) and error != account_mail.INVALID_TOKEN else '') + '''<fieldset data-token-actions class="access-token-actions"><div class="access-field"><label for="reset-password">Новый пароль</label><input id="reset-password" name="password" type="password" minlength="8" maxlength="256" autocomplete="new-password" required></div>
        <div class="access-field"><label for="reset-repeat">Повторите пароль</label><input id="reset-repeat" name="repeat_password" type="password" minlength="8" maxlength="256" autocomplete="new-password" required></div></fieldset>'''
    response = mail_response('Новый пароль', 'Откройте ссылку из письма или вставьте код из него. Ссылка одноразовая и действует 20 минут.', fields,
                            'Сменить пароль', error=error, token_form=True, status=status,
                            state='throttled' if status == 429 else 'invalid' if error == account_mail.INVALID_TOKEN else 'form', ready=status != 429)
    if status == 429:
        response.headers['Retry-After'] = str(retry)
    return response


@app.route('/email/confirm', methods=['GET', 'POST'])
def confirm_email_page():
    error, notice, status = '', '', 200
    if request.method == 'POST':
        raw = request.form.get('token', '')
        retry = mail_limit(fingerprint(SECRET_KEY, 'verify-input', raw[:256]), 'verify-token')
        if retry:
            response = mail_response('Подтверждение почты', '', '', '', error=f'Повторите через {retry} сек.', ready=False, status=429, state='throttled')
            response.headers['Retry-After'] = str(retry)
            return response
        try:
            complete = account_mail.confirm_email(get_db, SECRET_KEY, raw)
            notice = 'Почта подтверждена. Теперь она доступна для восстановления пароля.' if complete else 'Подтверждение получено. Для завершения смены подтвердите второй ящик.'
        except ValueError as exc:
            error, status = str(exc), 400
    return mail_response('Подтверждение почты', 'Подтвердите действие, которое вы запросили в профиле. Простое открытие ссылки ничего не меняет.', token_field(),
                         'Подтвердить', error, notice, token_form=True, ready=not bool(notice), status=status,
                         state=('confirmed' if complete else 'pending-confirmation') if notice else 'invalid' if error == account_mail.INVALID_TOKEN else 'form')


@app.route('/profile/email', methods=['GET', 'POST'])
@login_required
def profile_email():
    user, error, notice, status = get_current_user(), '', '', 200
    settings = app.config['MAIL_SETTINGS']
    if request.method == 'POST':
        if not settings:
            error, status = 'Отправка почты пока не подключена.', 503
        else:
            source = client_source(request.remote_addr, request.headers.get('X-Forwarded-For', ''), TRUSTED_AUTH_PROXIES)
            retry = reserve_supervision_attempt(get_db, SECRET_KEY, user['id'], source, purpose='email-change-password')
            if retry:
                error, status = f'Слишком много попыток. Повторите через {retry} сек.', 429
            else:
                try:
                    address = account_mail.normalize_email(request.form.get('email', ''))
                    retry = mail_limit(address, 'verify-mail')
                    if retry:
                        error, status = f'Повторите отправку через {retry} сек.', 429
                    else:
                        account_mail.request_email(get_db, SECRET_KEY, settings, app.config['MAIL_DISPATCHER'], user['id'], address, request.form.get('password', ''))
                        notice = 'Подтверждение поставлено на отправку. Проверьте почту и папку «Спам». При смене адреса письмо придёт в оба ящика.'
                except ValueError as exc:
                    error, status = str(exc), 400
    with closing(get_db()) as conn:
        email = account_mail.email_for(conn, user['id'])
    body = email_panel(email, csrf_token(), error, notice, ready=bool(settings), submitted=request.form.get('email', '')[:254] if error else None)
    response = app.make_response(render_collaboration_page(user, 'Почта и восстановление', body, status=status, back_url='/profile', back_label='В профиль'))
    if status == 429:
        response.headers['Retry-After'] = str(retry)
    return response


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    user = get_current_user()
    message = ""
    error = ""

    if request.method == "POST":
        old_password = request.form.get("old_password", "")
        new_password = request.form.get("new_password", "")
        repeat_password = request.form.get("repeat_password", "")

        try:
            token = replace_password(get_db, SECRET_KEY, user['id'], old_password, new_password, repeat_password)
            establish_session(user['id'], token)
            message = 'Пароль изменён. Другие сеансы этого аккаунта завершены.'
        except ValueError as exc:
            error = str(exc)

    with closing(get_db()) as conn:
        email = account_mail.email_for(conn, user['id'])
    body = profile_panel(user, len(get_projects()), email, csrf_token(), message, error,
                         ready=bool(app.config['MAIL_SETTINGS']))
    return render_page(PAGE_STYLE + account_assets() + f'<div class="container">{render_header(user)}{body}</div>')


# =========================================================
# LOGOUT
# =========================================================

@app.route("/logout", methods=["POST"])
@login_required
def logout():

    user = get_current_user()
    target = "/teacher/login" if user is not None and user["role"] == "teacher" else "/login"
    revoke_session(get_db, SECRET_KEY, session.get('auth_token'))
    browser = session.get('auth_browser')
    session.clear()
    if isinstance(browser, str):
        session['auth_browser'] = browser

    return redirect(target)


# =========================================================
# MAIN PAGE
# =========================================================

@app.route("/")
@login_required
def index():
    user = get_current_user()
    if user['role'] == 'teacher':
        return teacher_cabinet()
    with closing(get_db()) as conn:
        today = business_today()
        projects = get_projects(with_counts=True, connection=conn, today=today)
        try:
            result_params = result_parameters(request.args, projects)
            selected = result_parameters({'result_project': request.args.get('project', '')}, projects)['project']
            selected = selected or result_params['project']
        except ValueError as error:
            return render_error_page('Некорректный фильтр', str(error), 400)
        except PermissionError as error:
            return render_error_page('Нет доступа', str(error), 403)
        project_states = load_project_states(conn, user) if projects else {}
        if projects and not selected:
            selected = next((p['id'] for p in projects if project_states.get(p['id'], {}).get('tone') == 'revision'),
                            projects[0]['id'])
        result_params['home_project'] = selected
        result_rows = load_results(conn, user, result_params)
        groups = own_groups(conn, user)
        home_assignments = (assignments.student_assignments(conn, user['id'], assignments.HOME_ASSIGNMENTS_LIMIT)
                            if any(not group['archived'] for group in groups) else ())
        try:
            focus = load_focus(conn, user, next(p for p in projects if p['id'] == selected)) if selected else None
        except PermissionError as error:
            return render_error_page('Нет доступа', str(error), 403)
        notification_data = notification_feed(conn, user['id'], bell=True)
    results = render_results(result_rows, result_params, projects)
    header = render_header(user, notification_data)
    messages = ''.join(f'<div class="{escape(category, quote=True)}" role="status">{escape(message)}</div>'
                       for category, message in get_flashed_messages(with_categories=True))
    return render_page(PAGE_STYLE + '<link rel="stylesheet" href="/static/student-results.css?v=20261015">'
                       + '<link rel="stylesheet" href="/static/student-home.css?v=20261209">'
                       + student_dashboard(projects, csrf_token(), header, messages, results, focus,
                                           any(key.startswith("result_") for key in request.args), groups=groups,
                                           project_states=project_states, today=today, class_assignments=home_assignments))


# =========================================================
# CREATE PROJECT
# =========================================================

@app.route(
    "/add_project",
    methods=["POST"]
)
@login_required
def create_project():
    if get_current_user()['role'] != 'student':
        return render_error_page('Нет доступа', 'Проекты создают ученики. Учитель проверяет результаты в кабинете.', 403)

    name = request.form.get(
        "name",
        ""
    ).strip()


    if not name:

        flash(
            "Введите название проекта.",
            "error"
        )

        return redirect("/")

    if len(name) > 80:

        flash(
            "Название проекта должно быть не длиннее 80 символов.",
            "error"
        )

        return redirect("/")


    add_project(name)

    flash(
        "Проект создан!",
        "success"
    )

    return redirect("/")


# =========================================================
# PROJECT PAGE
# =========================================================

@app.route(
    "/project/<int:project_id>"
)
@login_required
def project(project_id, stage_submitted=None, stage_error="", work_mode=False, unsaved="", upload_names=()):

    current_user = get_current_user()
    with closing(get_db()) as conn:
        details = get_project_details(project_id, connection=conn, workspace=True)
        if details is None:
            return render_error_page('Нет доступа', 'Проект не найден или вы не участвуете в нём.', 403)
        all_tasks = get_tasks(project_id, connection=conn)
        task_update_history = get_task_update_history(project_id, connection=conn)
        members = get_project_members(project_id, connection=conn)
        stages = get_stages(conn, project_id)
        defense = dict(state=details['defense_state'], revision=details['defense_revision'],
                       teacher_comment=details['defense_comment'])
        criteria = project_criteria.load(conn, project_id)
        accepted_topic = stages[0]['result'] if stages[0]['state'] == 'done' else ''
        goal, goal_label = project_passport.goal_fields(details['goal'], accepted_topic)
        criterion_files = []
        if current_user['role'] == 'teacher':
            _, current = stage_summary(stages)
            if current and current['state'] == 'review' and (current_criteria := criteria.get(current['number'])):
                item = current_criteria[0]
                history_id = item['submission_id'] if item['submission_revision'] == current['revision'] else None
                criterion_files = attachment_metadata(conn, [history_id]).get(history_id, ()) if history_id else ()
        assessment_column = 'teacher_id' if current_user['role'] == 'teacher' else 'student_id'
        published_assessments = conn.execute(f'''SELECT a.scores_json, u.username AS teacher_name
            FROM project_assessments a JOIN users u ON u.id=a.teacher_id
            WHERE a.project_id=? AND a.state='published' AND a.{assessment_column}=?
            ORDER BY a.updated_at DESC, a.teacher_id''', (project_id, current_user['id'])).fetchall()
        notification_data = notification_feed(conn, current_user['id'], bell=True)
    project_name = details['name']
    student_counts = defaultdict(lambda: [0, 0])
    for task in all_tasks:
        counts = student_counts[task['assignee_id']]
        counts[0] += 1
        counts[1] += task['status'] == 'done'
    student_progress = [dict(id=member['id'], username=member['username'],
                             task_count=student_counts[member['id']][0],
                             completed_count=student_counts[member['id']][1])
                        for member in members if member['role'] == 'student'] if current_user['role'] == 'teacher' else []
    owner = current_user['role'] == 'student' and details['owner_id'] == current_user['id']

    # One calendar snapshot for filters, labels, metrics and project summary.
    deadline_today = business_today()
    # ---------- фильтры (поиск, приоритет, только мои, срок) ----------

    board_args = request.args
    if request.method == 'POST' and request.path.endswith(('/add', '/stages')):
        try:
            board_args = dict(parse_qsl(urlsplit(board_return(project_id, request.form.get('return_to'))).query, max_num_fields=20))
        except ValueError:
            board_args = {}
    if stage_error:
        # The failed current-stage form stays visible even if an old return URL
        # points at a different stage. Keep the other validated task filters.
        _, error_stage = stage_summary(stages)
        board_args = dict(board_args, view_stage=str(error_stage['number'] if error_stage else 5))
    search_query = board_args.get("q", "").strip()[:100]
    priority_filter = board_args.get("priority", "")
    if priority_filter not in ("low", "normal", "high", "urgent"):
        priority_filter = ""
    only_mine = current_user['role'] == 'student' and board_args.get("mine") == "1"
    deadline_filter = board_args.get('due', '')
    if deadline_filter not in DEADLINE_FILTERS:
        deadline_filter = ''
    sort_mode = board_args.get('sort', 'priority')
    if sort_mode not in TASK_SORTS:
        sort_mode = 'priority'

    tasks = list(all_tasks)

    if search_query:
        normalized_query = search_query.lower()
        tasks = [
            task for task in tasks
            if normalized_query in task["title"].lower()
        ]

    if priority_filter in ("low", "normal", "high", "urgent"):
        tasks = [
            task for task in tasks
            if (task["priority"] or "normal") == priority_filter
        ]

    if only_mine:
        tasks = [
            task for task in tasks
            if task["assignee_id"] == current_user["id"]
        ]

    if deadline_filter:
        tasks = [task for task in tasks if matches_deadline(
            deadline_info(task['deadline'], task['status'], deadline_today), deadline_filter)]
    tasks.sort(key=lambda task: task_sort_key(task, sort_mode))
    filters_active = bool(search_query or priority_filter or only_mine or deadline_filter)
    assignee_filter = board_args.get('assignee', '')
    if assignee_filter not in {'none', *[str(m['id']) for m in members if m['role'] == 'student']}:
        assignee_filter = ''
    stage_filter = board_args.get('stage', '')
    if stage_filter not in ('none','1','2','3','4','5'):
        stage_filter = ''
    column = board_args.get('column', 'todo')
    if column not in ('todo','progress','done'):
        column = 'todo'
    if assignee_filter:
        tasks = [t for t in tasks if (t['assignee_id'] is None if assignee_filter == 'none' else str(t['assignee_id']) == assignee_filter)]
    if stage_filter:
        tasks = [t for t in tasks if (t['stage_number'] is None if stage_filter == 'none' else str(t['stage_number']) == stage_filter)]
    filters_active = filters_active or bool(assignee_filter or stage_filter)
    refresh_board = filters_active or sort_mode != 'priority'

    # Every shortcut must point to a card that is visible under these filters.
    near_tasks = urgent_tasks(tasks, deadline_today)
    hot_items = ''.join(f'<li><a href="#task-{item["id"]}">{escape(item["title"])} — {escape(item["text"])}</a></li>'
                        for item in near_tasks)
    hot_html = (f'<div class="hot-strip" data-deadline-strip {"hidden" if not near_tasks else ""}>'
                f'<strong>Задачи с ближайшими сроками</strong><small>{TIMEZONE_LABEL} · не сроки проверки учителем</small>'
                f'<ul data-deadline-list>{hot_items}</ul></div>')

    filter_summary = (f'<p class="board-filter-summary">Показано {len(tasks)} из {len(all_tasks)} задач. '
                      'Показатели проекта учитывают все задачи команды.</p>')
    if filters_active and not tasks:
        filter_summary += '<div class="board-filter-empty" role="status">Нет задач по выбранным условиям. Измените фильтры или нажмите «Сбросить».</div>'
    board_state = dict(q=search_query, priority=priority_filter, mine='1' if only_mine else '',
                       due=deadline_filter, sort=sort_mode, assignee=assignee_filter, stage=stage_filter, column=column, view_stage=board_args.get('view_stage', '') if board_args.get('view_stage') in ('1','2','3','4','5') else '')
    filters_html = render_filters(project_id, current_user, members, board_state)
    canonical_filters = {k:v for k,v in board_state.items() if v and not (k == 'sort' and v == 'priority') and not (k == 'column' and v == 'todo')}
    board_location = f'/project/{project_id}' + ('?' + urlencode(canonical_filters) if canonical_filters else '')


    todo_tasks = [
        task
        for task in tasks
        if task["status"] == "todo"
    ]

    progress_tasks = [
        task
        for task in tasks
        if task["status"] == "progress"
    ]

    done_tasks = [
        task
        for task in tasks
        if task["status"] == "done"
    ]


    total_tasks = len(all_tasks)
    completed_tasks = sum(1 for task in all_tasks if task["status"] == "done")
    todo_count = sum(1 for task in all_tasks if task["status"] == "todo")
    progress_count = sum(1 for task in all_tasks if task["status"] == "progress")
    overdue_count = sum(
        1
        for task in all_tasks
        if deadline_info(task['deadline'], task['status'], deadline_today)['state'] == 'overdue'
    )


    progress = (
        round(
            completed_tasks
            / total_tasks
            * 100
        )
        if total_tasks
        else 0
    )


    # =====================================================
    # TASK CARD
    # =====================================================

    def render_task_card(task):

        deadline = deadline_info(task['deadline'], task['status'], deadline_today)

        done_class = (
            "done-card"
            if task["status"] == "done"
            else ""
        )


        priority_names = {
            "low": "Низкий",
            "normal": "Обычный",
            "high": "Высокий",
            "urgent": "Срочный"
        }


        priority = (
            task["priority"]
            or "normal"
        )


        priority_name = priority_names.get(
            priority,
            "Обычный"
        )


        # ВАЖНО:
        # Все значения заранее считаются здесь.
        # Благодаря этому внутри f-string нет
        # сложных выражений.

        task_id = task["id"]

        # Access to this project has already been checked; use loaded card data.
        # Mutation routes still perform their own database permission checks.
        can_update = current_user['role'] == 'student' and (owner or task["assignee_id"] == current_user["id"])
        draggable = "false"
        assignee_name = escape(task["assignee_name"] or "Не назначен")

        updates = task_update_history.get(task_id, [])
        latest_update_html = ""
        if updates:
            history_items = "".join(
                f'''<article class="task-report-entry">
                    <div class="task-report-head">
                        <strong>{escape(update["username"])}</strong>
                        <span>{format_timestamp(update["created_at"])}</span>
                    </div>
                    <p>{escape(update["body"])}</p>
                </article>'''
                for update in updates
            )

            latest_update_html = f"""
                <section class="task-report task-report-history">
                    <h3>Отчёты · {len(updates)}</h3>{history_items}
                </section>
            """
        else:
            latest_update_html = '<section class="task-report"><h3>Отчётов пока нет</h3></section>'

        report_form = ""
        if current_user["role"] == "student" and task["assignee_id"] == current_user["id"]:
            report_form = f"""
                <section class="task-report-compose">
                    <form method="post" action="/project/{project_id}/task/{task_id}/update">
                        {csrf_input()}
                        <input type="hidden" name="return_to" value="{escape(board_location + '#task-' + str(task_id),quote=True)}">
                        <label>Добавить отчёт<textarea name="body" maxlength="500" rows="3" required data-task-report
                            aria-label="Отчёт по задаче"
                            placeholder="Что сделали и какой результат получили?"></textarea></label>
                        <span class="task-report-count" data-report-count>0 / 500</span>
                        <button type="submit" data-ui-icon="save">Сохранить отчёт</button>
                    </form>
                </section>
            """

        delete_control = f"""
            <form action="/project/{project_id}/delete/{task_id}" method="post">
                {csrf_input()}
                <input type="hidden" name="return_to" value="{escape(board_location + '#task-board',quote=True)}">
                <button type="submit" class="delete-task" title="Удалить задачу" data-ui-icon="trash">Удалить</button>
            </form>
        """ if owner and not updates else ""

        task_title = escape(
            task["title"]
        )
        assignee_initials = escape(''.join(word[0] for word in (task['assignee_name'] or '').split()[:2]).upper() or '—')

        safe_deadline = escape(deadline_text(deadline))
        deadline_class = deadline['css']

        low_selected = (
            "selected"
            if priority == "low"
            else ""
        )

        normal_selected = (
            "selected"
            if priority == "normal"
            else ""
        )

        high_selected = (
            "selected"
            if priority == "high"
            else ""
        )

        urgent_selected = (
            "selected"
            if priority == "urgent"
            else ""
        )

        status_options = ''.join(
            f'<option value="{value}" {"selected" if task["status"] == value else ""}>{label}</option>'
            for value, label in (("todo", "К выполнению"), ("progress", "В работе"), ("done", "Готово"))
        )
        status_control = f'''<label class="task-status-control" for="task-status-{task_id}">Статус задачи
            <select id="task-status-{task_id}" class="task-status-select" aria-label="Статус задачи: {task_title}" onchange="changeTaskStatus(this)">
                {status_options}
            </select></label>''' if can_update else ''
        detail_status = status_control.replace(f'task-status-{task_id}"', f'task-status-{task_id}-detail"')
        readonly_status = {"todo":"К выполнению", "progress":"В работе", "done":"Готово"}[task["status"]]

        priority_control = f"""
            <label class="task-priority-control">Приоритет<select class="task-priority-select" data-task-id="{task_id}" aria-label="Приоритет задачи: {task_title}" onchange="changePriority(this)">
                <option value="low" {low_selected}>Низкий</option>
                <option value="normal" {normal_selected}>Обычный</option>
                <option value="high" {high_selected}>Высокий</option>
                <option value="urgent" {urgent_selected}>Срочный</option>
            </select></label>
        """ if owner else ""
        edit_control = f'''<details class="task-edit"><summary data-ui-icon="edit">Редактировать задачу</summary>
            <form method="post" action="/project/{project_id}/edit/{task_id}" class="board-task-form">
            {csrf_input()}<input type="hidden" name="return_to" value="{escape(board_location + '#task-' + str(task_id),quote=True)}">
            {task_edit_fields(task, members)}<button data-ui-icon="save">Сохранить задачу</button></form></details>''' if owner else ''
        description_html = f'<p class="task-description" tabindex="0">{escape(task["description"])}</p>' if task['description'] else '<p class="t-muted">Описание пока не добавлено.</p>'
        stage_html = f'<a class="task-stage" href="/project/{project_id}/stages#stage-{task["stage_number"]}">Этап {task["stage_number"]} {icon('arrow')}</a>' if task['stage_number'] else '<span class="task-stage">Без этапа</span>'


        return f"""
        <div
            class="task-card {done_class}"
            id="task-{task_id}"
            draggable="{draggable}"
            data-task-id="{task_id}"
            data-deadline="{escape(task['deadline'] or '', quote=True)}"
            data-priority="{escape(priority, quote=True)}"
            data-task-state="{task['status']}"
            data-task-stage="{task['stage_number'] or 'none'}"
        >

            <details class="board-disclosure task-details" id="task-details-{task_id}">
                <summary class="task-title">{task_title}</summary>
                <div class="task-detail-content"><h2>{task_title}</h2>
                    <div class="task-detail-controls">{detail_status if can_update else '<div><span>Статус задачи</span><strong>' + readonly_status + '</strong></div>'}{priority_control if owner else '<div><span>Приоритет</span><strong>' + priority_name + '</strong></div>'}</div>
                    <div class="task-detail-meta"><span>Ответственный: {assignee_name}</span><span class="task-detail-deadline {deadline_class}">{safe_deadline}</span></div>
                    <p>{stage_html}</p><h3 class="task-description-heading">Что нужно сделать</h3>{description_html}
                    {latest_update_html}{report_form}{edit_control}
                    {delete_control}
                </div>
            </details>
            <div class="task-card-badges"><span class="task-deadline {deadline_class}">{icon('calendar')} {safe_deadline}</span>
                <span class="task-priority priority-{escape(priority)}">{priority_name}</span></div>
            <div class="task-card-bottom"><div class="task-footer"><span class="task-avatar" aria-hidden="true">{assignee_initials}</span>
                <span class="task-assignee">{assignee_name}<small>Отчётов: {len(updates)}</small></span></div>
                <div class="pw-row-state">{status_control if can_update else '<span>' + readonly_status + '</span>'}</div></div>

        </div>
        """


    # =====================================================
    # MEMBERS HTML
    # =====================================================

    members_html = ""


    for member in members:

        member_username = escape(
            member["username"]
        )

        role_name = (
            "Учитель"
            if member["role"] == "teacher"
            else "Ученик"
        )


        remove_button = ""


        if (
            owner
            and member["role"] == 'student'
            and member["id"]
            != current_user["id"]
        ):

            member_id = member["id"]

            remove_button = f"""
            <form
                action="/project/{project_id}/remove_member/{member_id}"
                method="post"
            >
                {csrf_input()}

                <button
                    type="submit"
                    class="secondary"
                 data-ui-icon="trash">
                    Удалить
                </button>

            </form>
            """


        members_html += f"""
        <div class="member">

            <b>
                {member_username}
            </b>

            <span class="role">
                {role_name}
            </span>

            {remove_button}

        </div>
        """

    student_progress_html = ""

    if current_user["role"] == "teacher":
        for student in student_progress:
            task_count = student["task_count"]
            completed_count = student["completed_count"]
            student_percent = (
                round(completed_count / task_count * 100)
                if task_count else 0
            )
            student_progress_html += f"""
            <div class="member">
                <b>{escape(student['username'])}</b>
                <span class="role" data-student-progress="{student['id']}">{completed_count} из {task_count} задач · {student_percent}%</span>
            </div>
            """

        if not student_progress_html:
            student_progress_html = "<p>В проекте пока нет учеников. Владелец проекта формирует команду.</p>"

    teacher_dashboard = f"""
    <div class="card">
        <h2>Прогресс учеников</h2>
        {student_progress_html}
    </div>
    """ if current_user["role"] == "teacher" else ""

    create_values = request.form.to_dict() if request.method == 'POST' and request.path.endswith('/add') else None
    create_error = ' '.join(text for category,text in session.get('_flashes',[]) if category == 'error') if create_values is not None else ''
    default_task_stage = board_state.get('view_stage') or (board_state.get('stage') if board_state.get('stage') in ('1','2','3','4','5') else str(stage_summary(stages)[1]['number'] if stage_summary(stages)[1] else 5))
    add_task_section = create_form(project_id, members, csrf_input(), board_location + '#task-board',
                                   create_values if create_values is not None else {'stage_number': default_task_stage}, create_error) if owner else ''


    # =====================================================
    # OWNER SECTION
    # =====================================================

    owner_section = ""


    if owner:
        end_request_form = f'<form method="post" action="/supervision">{csrf_input()}<input type="hidden" name="project_id" value="{project_id}"><button class="secondary" name="action" value="end">Запросить завершение сопровождения</button></form>' if any(m['role'] == 'teacher' for m in members) else ''
        owner_section = f"""
        <div class="card" id="project-members">

            <h2>
                Добавить участника
            </h2>

            <form
                action="/project/{project_id}/add_member"
                method="post"
                class="member-add-form"
            >
                {csrf_input()}

                <input
                    name="username"
                    placeholder="Логин ученика"
                    aria-label="Логин участника"
                    required
                >

                <button type="submit" data-ui-icon="plus">
                    Добавить
                </button>

            </form>

            <p>
                Только владелец проекта
                может добавлять учеников. Руководитель подключается через приглашение.
            </p>
            <a class="action-link" href="/supervision">Подключение и смена руководителя {icon('arrow')}</a>
            {end_request_form}

        </div>
        """


    # =====================================================
    # MESSAGES
    # =====================================================

    messages = ""


    for message in session.pop(
        "_flashes",
        []
    ):

        category, text = message

        messages += f'<div data-project-feedback>{notice(text, error=category == "error")}</div>'


    criteria_html = project_criteria.overview(project_id, criteria, goal, goal_label, current_user['role'] == 'teacher',
                                              sum(s['state'] == 'done' for s in stages))
    workspace_html = render_workspace(project_id, project_name, current_user, owner, members,
                                      stages, defense, published_assessments, all_tasks,
                                      completed_tasks, progress, overdue_count, today=deadline_today,
                                      active='tasks' if work_mode else 'overview', criteria_html=criteria_html)
    work_html, selected_stage = render_project_work(project_id, current_user, owner, members,
        stages, defense, published_assessments, tasks, all_tasks, render_task_card,
        filters_html + '<details class="board-deadlines"><summary data-ui-icon="calendar">Ближайшие сроки</summary>' + hot_html + '</details>',
        add_task_section, board_state, csrf_token(), stage_submitted, stage_error, unsaved,
        criteria_by_stage=criteria, criterion_files=criterion_files, upload_names=upload_names)
    return render_page(
        PAGE_STYLE
        + f"""
        <link rel="stylesheet" href="/static/project-workspace.css?v=20261118-home-settings">
        {project_criteria.STYLE}
        <link rel="stylesheet" href="/static/task-board.css?v=20261118-home-settings"><link rel="stylesheet" href="/static/project-work.css?v=20261115-cabinet"><script src="/static/project-work.js?v=20261209-drafts" defer></script><script src="/static/task-board.js?v=20261031" defer></script>
        <div class="container">
            {render_header(current_user, notification_data)}
            <main class="project-workspace" data-work-screens="project" data-project-views data-work-default="{int(work_mode)}">
                <div class="work-project-returns"><a href="{project_list_url(current_user['role'], project_id)}" class="back">{icon('arrow-left')} Все проекты</a>
                {'<a class="action-link" href="/teacher#review-queue">К очереди проверки</a>' if current_user['role'] == 'teacher' else ''}</div>
                {messages}
                {workspace_html}


                <section class="project-metrics">

                    <div class="metric-card metric-todo">
                        <span>Новые</span>
                        <strong>{todo_count}</strong>
                    </div>

                    <div class="metric-card metric-progress">
                        <span>В работе</span>
                        <strong>{progress_count}</strong>
                    </div>

                    <div class="metric-card metric-done">
                        <span>Готово</span>
                        <strong>{completed_tasks}</strong>
                    </div>

                    <div class="metric-card metric-overdue">
                        <span>Просрочено</span>
                        <strong>{overdue_count}</strong>
                    </div>

                </section>


                <div class="project-work" id="task-board" data-workspace="1" data-work-active="{int(bool(filters_active or board_state['view_stage'] or sort_mode != 'priority'))}" data-selected-stage="{selected_stage}" data-result-error-stage="{selected_stage if stage_error else ''}" data-project-url="/project/{project_id}" data-board-location="{escape(board_location,quote=True)}" data-board-refresh="1" data-column="{column}" data-open-create="{int(create_values is not None)}">
                    {work_html}
                </div>

                <div class="ui-project-teacher-details">{teacher_dashboard}</div>



                <div class="card ui-project-team-controls">

                    <h2>
                        Участники
                    </h2>

                    {
                        members_html
                        if members_html
                        else
                        "<p>Участников пока нет.</p>"
                    }

                </div>


                <div class="ui-project-team-controls">{owner_section}</div>

            </main>

        </div>
        """
    )


# =========================================================
# ADD MEMBER
# =========================================================

@app.route(
    "/project/<int:project_id>/add_member",
    methods=["POST"]
)
@login_required
def add_member(project_id):

    if not is_project_owner(project_id):

        return (
            "Только владелец проекта может "
            "добавлять участников.",
            403
        )


    username = request.form.get(
        "username",
        ""
    ).strip()


    if not username:

        flash(
            "Введите логин пользователя.",
            "error"
        )

        return redirect(
            f"/project/{project_id}"
        )


    conn = get_db()
    begin_project_write(conn, project_id)
    if conn.execute('SELECT 1 FROM projects WHERE id=? AND owner_id=?', (project_id, get_current_user()['id'])).fetchone() is None:
        conn.close()
        return render_error_page('Нет доступа', 'Владелец проекта изменился. Обновите страницу.', 403)

    user = conn.execute(
        """
        SELECT id, role
        FROM users
        WHERE username = ?
        """,
        (username,)
    ).fetchone()


    if user is None:

        conn.close()

        flash(
            f"Пользователь {username} не найден.",
            "error"
        )

        return redirect(
            f"/project/{project_id}"
        )


    if user['role'] != 'student':
        conn.close()
        return render_error_page('Нужно приглашение', 'Учителя нельзя добавить по логину. Примите его приглашение в разделе «Руководитель проекта».', 403)

    current_user = get_current_user()


    if user["id"] == current_user["id"]:

        conn.close()

        flash(
            "Вы уже являетесь владельцем этого проекта.",
            "error"
        )

        return redirect(
            f"/project/{project_id}"
        )


    existing = conn.execute(
        """
        SELECT 1
        FROM project_members
        WHERE project_id = ?
        AND user_id = ?
        """,
        (
            project_id,
            user["id"]
        )
    ).fetchone()


    if existing is not None:

        conn.close()

        flash(
            "Этот пользователь уже является "
            "участником проекта.",
            "error"
        )

        return redirect(
            f"/project/{project_id}"
        )


    conn.execute(
        """
        INSERT INTO project_members
        (project_id, user_id)
        VALUES (?, ?)
        """,
        (
            project_id,
            user["id"]
        )
    )


    conn.commit()
    conn.close()


    flash(
        f"Пользователь {username} "
        f"добавлен в проект.",
        "success"
    )


    return redirect(
        f"/project/{project_id}"
    )


# =========================================================
# REMOVE MEMBER
# =========================================================

@app.route(
    "/project/<int:project_id>/remove_member/<int:user_id>",
    methods=["POST"]
)
@login_required
def remove_member(
    project_id,
    user_id
):

    if not is_project_owner(project_id):

        return (
            "Только владелец проекта может "
            "удалять участников.",
            403
        )


    current_user = get_current_user()


    if user_id == current_user["id"]:

        flash(
            "Владельца проекта нельзя удалить.",
            "error"
        )

        return redirect(
            f"/project/{project_id}"
        )


    conn = get_db()
    begin_project_write(conn, project_id)
    if conn.execute('SELECT 1 FROM projects WHERE id=? AND owner_id=?', (project_id, current_user['id'])).fetchone() is None:
        conn.close()
        return render_error_page('Нет доступа', 'Владелец проекта изменился. Обновите страницу.', 403)

    target = conn.execute('SELECT role FROM users WHERE id=?', (user_id,)).fetchone()
    if target and target['role'] == 'teacher':
        conn.close()
        return render_error_page('Руководитель защищён', 'Удаление учителя учеником запрещено. Запросите согласованную смену или завершение в разделе «Руководитель проекта».', 403)

    removed = conn.execute(
        """
        DELETE FROM project_members
        WHERE project_id = ?
        AND user_id = ?
        """,
        (
            project_id,
            user_id
        )
    )

    if not removed.rowcount:
        conn.close()
        flash('Этот пользователь не является участником проекта.', 'error')
        return redirect(f'/project/{project_id}')
    conn.execute('DELETE FROM team_member_roles WHERE project_id=? AND user_id=?', (project_id, user_id))
    conn.execute("UPDATE team_invitations SET state='cancelled',updated_at=CAST(CURRENT_TIMESTAMP AS TEXT) WHERE project_id=? AND invitee_id=? AND state='pending'", (project_id, user_id))
    conn.execute(
        """
        UPDATE tasks
        SET assignee_id = NULL
        WHERE project_id = ?
        AND assignee_id = ?
        """,
        (project_id, user_id)
    )


    conn.commit()
    conn.close()


    flash(
        "Участник удалён из проекта.",
        "success"
    )


    return redirect(
        f"/project/{project_id}"
    )


# =========================================================
# ADD TASK
# =========================================================

@app.route(
    "/project/<int:project_id>/add",
    methods=["POST"]
)
@login_required
def add_project_task(project_id):

    if not is_project_owner(project_id):

        return (
            "Проект не найден или у вас нет доступа.",
            403
        )


    title = request.form.get(
        "title",
        ""
    ).strip()


    deadline = request.form.get(
        "deadline",
        ""
    ).strip()


    priority = request.form.get(
        "priority",
        "normal"
    )

    assignee_id = request.form.get(
        "assignee_id",
        type=int
    )
    target = board_return(project_id, request.form.get('return_to'))
    try:
        description, stage_number = task_fields(request.form)
    except ValueError as exc:
        flash(str(exc), 'error')
        return project(project_id), 400
    if not title or len(title) > 160 or not is_valid_date(deadline):
        flash('Введите название до 160 символов и корректную дату дедлайна.', 'error')
        return project(project_id), 400
    try:
        add_task(project_id, title, deadline, priority, assignee_id, description, stage_number)
    except ValueError as exc:
        return render_error_page('Нет доступа', str(exc), 403)
    flash('Задача создана. Если она не видна, проверьте активные фильтры.', 'success')

    return redirect(target)


# =========================================================
# CHANGE TASK STATUS
# =========================================================

@app.route(
    "/project/<int:project_id>/status",
    methods=["POST"]
)
@login_required
def change_task_status(project_id):

    if not user_has_project_access(project_id):

        return jsonify({
            "success": False,
            "error": "Нет доступа"
        }), 403


    data = request.get_json(
        silent=True
    )


    if not isinstance(data, dict) or not data:

        return jsonify({
            "success": False,
            "error": "Нет данных"
        }), 400


    task_id = data.get("task_id")
    status = data.get("status")


    if not valid_database_id(task_id) or not isinstance(status, str):

        return jsonify({
            "success": False,
            "error": "Неверный task_id"
        }), 400

    if not user_can_update_task(project_id, task_id):

        return jsonify({
            "success": False,
            "error": "Вы можете менять статус только своих задач"
        }), 403


    success = update_task_status(
        project_id,
        task_id,
        status
    )


    if not success:

        return jsonify({
            "success": False,
            "error": "Не удалось изменить статус"
        }), 400


    tasks = get_tasks(project_id)
    counts = {state: sum(task['status'] == state for task in tasks) for state in ('todo', 'progress', 'done')}
    counts['total'] = len(tasks)
    today = business_today()
    counts['overdue'] = sum(deadline_info(task['deadline'], task['status'], today)['state'] == 'overdue'
                            for task in tasks)
    counts['percent'] = percent(counts['done'], counts['total'])
    students = [dict(id=student['id'], done=student['completed_count'], total=student['task_count'])
                for student in get_student_progress(project_id)]
    updated_task = next((task for task in tasks if task['id'] == task_id), None)
    info = deadline_info(updated_task['deadline'], updated_task['status'], today) if updated_task else deadline_info(None)
    return jsonify(success=True, metrics=counts, students=students, deadline_text=task_deadline(tasks, today),
                   task_deadline=dict(text=deadline_text(info), css=info['css']), deadline_tasks=urgent_tasks(tasks, today))


@app.route(
    "/project/<int:project_id>/task/<int:task_id>/update",
    methods=["POST"]
)
@login_required
def submit_task_update(project_id, task_id):

    user = get_current_user()

    if user["role"] != "student" or not user_has_project_access(project_id):
        return (
            "Отчёт может отправить только ученик, которому назначена задача.",
            403
        )

    body = request.form.get("body", "").strip()

    if not body:
        flash("Напишите короткий отчёт перед отправкой.", "error")
        return redirect(board_return(project_id, request.form.get('return_to')))

    if len(body) > 500:
        flash("Отчёт должен быть не длиннее 500 символов.", "error")
        return redirect(board_return(project_id, request.form.get('return_to')))

    conn = get_db()
    assigned = conn.execute(
        "SELECT 1 FROM tasks WHERE id = ? AND project_id = ? AND assignee_id = ?",
        (task_id, project_id, user["id"])
    ).fetchone()
    conn.close()

    if assigned is None:
        return (
            "Отчёт можно отправить только по назначенной вам задаче.",
            403
        )

    if not add_task_update(project_id, task_id, user["id"], body):
        return render_error_page('Нет доступа', 'Задача удалена или назначена другому участнику.', 403)
    flash("Отчёт сохранён в истории задачи.", "success")
    return redirect(board_return(project_id, request.form.get('return_to')))


# =========================================================
# CHANGE TASK PRIORITY
# =========================================================

@app.route(
    "/project/<int:project_id>/priority",
    methods=["POST"]
)
@login_required
def change_task_priority(project_id):

    if not is_project_owner(project_id):

        return jsonify({
            "success": False,
            "error": "Нет доступа"
        }), 403


    data = request.get_json(
        silent=True
    )


    if not isinstance(data, dict) or not data:

        return jsonify({
            "success": False,
            "error": "Нет данных"
        }), 400


    task_id = data.get(
        "task_id"
    )

    priority = data.get(
        "priority"
    )


    if not valid_database_id(task_id) or not isinstance(priority, str):

        return jsonify({
            "success": False,
            "error": "Неверный task_id"
        }), 400


    success = update_task_priority(
        project_id,
        task_id,
        priority
    )


    if not success:

        return jsonify({
            "success": False,
            "error": "Не удалось изменить приоритет"
        }), 400


    return jsonify({
        "success": True
    })


# =========================================================
# DELETE TASK
# =========================================================

@app.route(
    "/project/<int:project_id>/delete/<int:task_id>",
    methods=["POST"]
)
@login_required
def delete_project_task(
    project_id,
    task_id
):

    if not is_project_owner(project_id):

        return (
            "Проект не найден или у вас нет доступа.",
            403
        )


    deleted = delete_task(
        project_id,
        task_id
    )
    if not deleted:
        flash('Задача не удалена: задачи с отчётами сохраняют историю работы. Исправьте название или статус; если задачи уже нет, обновите страницу.', 'error')


    return redirect(board_return(project_id, request.form.get('return_to')))


# =========================================================
# TEACHER CABINET
# =========================================================

TEACHER_STYLE = ""


def percent(done, total):
    return round(done / total * 100) if total else 0


def render_header(user, notification_data=None):
    if notification_data is None:
        with closing(get_db()) as conn:
            count, rows = notification_feed(conn, user['id'], bell=True)
    else:
        count, rows = notification_data
    bell = render_bell(count, rows, csrf_input())
    return shell_header(user, request.path, bell, query=request.args)


@app.route('/notifications')
@login_required
def notifications_page():
    user = get_current_user()
    before = request.args.get('before')
    if before is not None:
        try:
            before = int(before)
        except (ValueError, TypeError):
            before = 0
        if not valid_database_id(before):
            return render_error_page('Некорректный адрес', 'Проверьте номер страницы уведомлений.', 400)
    with closing(get_db()) as conn:
        count, rows = notification_feed(conn, user['id'], before, limit=31)
    older = (f'<a class="action-link" href="/notifications?before={rows[29]["id"]}">Более ранние</a>'
             if len(rows) > 30 else '')
    # The first page already contains the latest header items. Reuse only within
    # this response; older pages must still fetch the latest items for the bell.
    header = render_header(user, (count, rows[:12]) if before is None else None)
    return render_page(PAGE_STYLE + f'''<div class="container">{header}
        <main class="notifications-page"><div class="notification-heading"><div><h1>Уведомления</h1><p>Непрочитанных: {count}</p></div>
        <form method="post" action="/notifications/read-all">{csrf_input()}
        <button class="secondary" type="submit" data-ui-icon="check">Прочитать все</button></form></div>
        {render_items(rows[:30], csrf_input())}{older}</main></div>''')


@app.route('/notifications/<int:notification_id>/read', methods=['POST'])
@app.route('/notifications/read-all', methods=['POST'])
@login_required
def read_notifications(notification_id=None):
    with closing(get_db()) as conn:
        if not mark_read(conn, get_current_user()['id'], notification_id):
            return render_error_page('Уведомление не найдено', 'Уведомление недоступно вашему аккаунту.', 404)
    return redirect('/notifications')


@app.route('/settings')
def site_settings():
    user = get_current_user()
    header = render_header(user) if user else access_header()
    section = request.args.get('section', 'appearance')
    lang = 'en' if request.cookies.get('mflow_settings_language') == 'en' else 'ru'
    muted, saved = set(), False
    if user and section == 'notifications':
        with closing(get_db()) as conn:
            muted = muted_notification_groups(conn, user['id'])
        saved = bool(session.pop('notification_settings_saved', False))
    return render_page(render_settings(header, user, section, lang, muted, csrf_input(), saved))


@app.post('/settings/language')
def settings_language():
    lang = request.form.get('language')
    if lang not in ('ru', 'en'):
        return render_error_page('Язык недоступен', 'Выбери русский или английский.', 400)
    response = redirect('/settings')
    response.set_cookie('mflow_settings_language', lang, path='/settings', max_age=365 * 86400,
                        secure=app.config['SESSION_COOKIE_SECURE'], httponly=True, samesite='Lax')
    return response


@app.post('/settings/notifications')
@login_required
def settings_notifications():
    user = get_current_user()
    try:
        with closing(get_db()) as conn:
            save_notification_groups(conn, user, request.form.getlist('notification'))
    except ValueError as error:
        return render_error_page('Настройки не сохранены', str(error), 400)
    session['notification_settings_saved'] = True
    return redirect('/settings?section=notifications')


def collaboration_token():
    return csrf_token()


def group_attempt(user):
    source = client_source(request.remote_addr, request.headers.get('X-Forwarded-For', ''), TRUSTED_AUTH_PROXIES)
    retry = reserve_supervision_attempt(get_db, SECRET_KEY, user['id'], source, purpose='learning-groups')
    if retry:
        return render_collaboration_page(user, 'Учебные группы', '<a href="/groups">К моим группам</a>',
            error=f'Слишком много попыток. Повторите через {retry} сек.', status=429)[0], 429, {'Retry-After': str(retry)}


@app.route('/groups', methods=['GET', 'POST'])
@login_required
def learning_groups_page():
    user = get_current_user()
    if request.method == 'POST':
        limited = group_attempt(user)
        if limited:
            return limited
    error, status, preview = '', 200, None
    with closing(get_db()) as conn:
        try:
            if request.method == 'POST':
                action = request.form.get('action')
                if action == 'create':
                    gid = create_group(conn, user, request.form)
                    flash('Учебная группа создана. Теперь можно пригласить класс по коду.')
                    return redirect(f'/groups/{gid}')
                if action == 'preview':
                    raw = request.form.get('code', '').strip()
                    preview = (preview_group_code(conn, user, raw), raw)
                elif action == 'join':
                    gid = join_group(conn, user, request.form.get('code', '').strip())
                    flash('Вы в учебной группе. Выберите свой проект; руководство согласуется отдельно.')
                    return redirect(f'/groups/{gid}')
                else:
                    raise ValueError('Выберите действие в актуальной форме.')
        except (ValueError, PermissionError) as exc:
            conn.rollback()
            error, status = str(exc), 403 if isinstance(exc, PermissionError) else 400
        archived = int(request.method == 'GET' and request.args.get('archive') == '1')
        page = bounded_page(request.args.get('page', '1')) if request.method == 'GET' else 1
        groups = own_groups(conn, user, archived, GROUPS_PAGE_SIZE + 1, (page - 1) * GROUPS_PAGE_SIZE)
        body = render_groups(groups[:GROUPS_PAGE_SIZE], user, csrf_token(), preview, form_open=bool(error or preview),
                             archived=archived, page=page, more=len(groups) > GROUPS_PAGE_SIZE)
    return render_collaboration_page(user, 'Учебные группы', body, error=error, status=status,
                                     back_url='/teacher' if user['role'] == 'teacher' else '/',
                                     back_label='К кабинету' if user['role'] == 'teacher' else 'На главную')


@app.get('/groups/assignments')
@login_required
def student_assignments_page():
    user = get_current_user()
    if user['role'] != 'student':
        return render_error_page('Нет доступа', 'Этот список заданий доступен ученику.', 403)
    page = bounded_page(request.args.get('page', '1'))
    page_size = assignments.PAGE_SIZE
    with closing(get_db()) as conn:
        rows = assignments.student_assignments(conn, user['id'], page_size + 1, (page - 1) * page_size)
    body = (assignments.STYLES + '<section class="group-panel">'
            + assignments.student_assignment_cards(rows[:page_size])
            + page_links('/groups/assignments', page, len(rows) > page_size) + '</section>')
    return render_collaboration_page(user, 'Мои задания', body, back_url='/groups', back_label='К учебным группам')


@app.route('/groups/<int:group_id>', methods=['GET', 'POST'])
@login_required
def learning_group_page(group_id):
    user = get_current_user()
    if not valid_database_id(group_id):
        return render_error_page('Некорректный адрес', 'Откройте учебные группы заново.', 400)
    if request.method == 'POST' and request.form.get('action') == 'invite':
        limited = group_attempt(user)
        if limited:
            return limited
    error, status, code = '', 200, None
    with closing(get_db()) as conn:
        try:
            group = group_for(conn, user, group_id)
        except PermissionError as exc:
            return render_error_page('Нет доступа', str(exc), 403)
        try:
            if request.method == 'POST':
                action = request.form.get('action')
                code = change_group(conn, user, group_id, request.form)
                if action == 'leave':
                    flash('Вы вышли из группы. Проект и действующее руководство сохранены.')
                    return redirect('/groups')
                if action != 'invite':
                    flash('Запрос сопровождения создан. Откройте «Руководитель проекта» для согласования.' if action == 'propose'
                          else 'Проект создан и выбран для группы.' if action == 'create_project'
                          else 'Выбор проекта для группы обновлён. Доступ к работам не изменён.' if action == 'select'
                          else 'Группа обновлена. Проекты и действующее руководство сохранены.')
                    return redirect(f'/groups/{group_id}')
                group = group_for(conn, user, group_id)
            data = roster(conn, user, group, request.args)
        except (ValueError, PermissionError) as exc:
            conn.rollback()
            error, status = str(exc), 403 if isinstance(exc, PermissionError) else 400
            try:
                group = group_for(conn, user, group_id)
            except PermissionError:
                return render_error_page('Нет доступа', 'Вы больше не состоите в учебной группе.', 403)
            data = roster(conn, user, group, {})
        overview = assignments.classroom_overview(conn, group) if data['teacher'] else assignments.group_assignment_section(conn, group)
        body = render_group(conn, user, group, data, csrf_token(), code, overview)
    return render_collaboration_page(user, group['name'], body, error=error, status=status,
                                     back_url='/groups', back_label='Учебные группы')


@app.route('/groups/<int:group_id>/assignments', methods=['GET', 'POST'])
@app.route('/groups/<int:group_id>/assignments/<int:assignment_id>', methods=['GET', 'POST'])
@login_required
def group_assignments_page(group_id, assignment_id=None):
    user = get_current_user()
    if not valid_database_id(group_id) or (assignment_id is not None and not valid_database_id(assignment_id)):
        return render_error_page('Некорректный адрес', 'Откройте учебную группу заново.', 400)
    base = f'/groups/{group_id}/assignments'
    error, status, submitted = '', 200, None
    with closing(get_db()) as conn:
        try:
            group = group_for(conn, user, group_id)
            assignment = assignments.assignment_for(conn, group_id, assignment_id) if assignment_id is not None else None
        except PermissionError as exc:
            return render_error_page('Нет доступа', str(exc), 403)
        if request.method == 'POST':
            try:
                action = request.form.get('action')
                if action == 'save':
                    assignment_id = assignments.save_assignment(conn, user, group_id, request.form, assignment_id)
                    flash('Задание сохранено.')
                elif assignment is not None and action == 'queue_analysis':
                    if user['role'] != 'teacher' or group['teacher_id'] != user['id']:
                        raise PermissionError('Проверка доступна учителю этой группы.')
                    class_analysis.enqueue(conn, assignment_id, user['id'], request.form.getlist('history_id'),
                                           submission_analysis.configured_model())
                    flash('Выбранные сдачи поставлены в очередь разбора.')
                    return redirect(f'{base}/{assignment_id}?view=review#class-progress')
                elif assignment is not None and action in ('create_project', 'link_project', 'propose'):
                    assignments.link_project(conn, user, group_id, assignment_id, request.form)
                    flash('Предложение сопровождения отправлено.' if action == 'propose' else 'Проект связан с заданием.')
                else:
                    raise ValueError('Выберите действие в актуальной форме.')
                return redirect(f'{base}/{assignment_id}')
            except PermissionError as exc:
                conn.rollback()
                return render_error_page('Нет доступа', str(exc), 403)
            except ValueError as exc:
                conn.rollback()
                error, status = str(exc), 400
                try:
                    group = group_for(conn, user, group_id)
                    if assignment is not None:
                        assignment = assignments.assignment_for(conn, group_id, assignment_id)
                except PermissionError as denied:
                    return render_error_page('Нет доступа', str(denied), 403)
                if action == 'save' and (assignment is None or request.form.get('revision') == str(assignment['revision'])):
                    submitted = request.form
        if assignment is None:
            results = user['role'] == 'teacher' and request.args.get('mode') == 'results' and submitted is None
            body = assignments.render_assignments(conn, user, group, csrf_token(),
                bounded_page(request.args.get('page', '1')), submitted, results=results,
                create=request.args.get('create') == '1')
            title = 'Результаты класса' if results else 'Задания группы'
            back_url, back_label = f'/groups/{group_id}', group['name']
        else:
            body = assignments.render_assignment(conn, user, group, assignment, csrf_token(), request.args, submitted)
            title, back_url, back_label = assignment['title'], base, 'Задания группы'
    return render_collaboration_page(user, title, body, error=error, status=status, back_url=back_url, back_label=back_label)


@app.route('/supervision', methods=['GET', 'POST'])
@login_required
def supervision_page():
    user = get_current_user()
    selected = request.args.get('project')
    try:
        selected_id = form_database_id(selected) if selected is not None else None
    except ValueError:
        return render_error_page('Некорректный проект', 'Откройте раздел руководителя из проекта.', 400)
    before = request.args.get('before', type=int)
    if 'before' in request.args and not valid_database_id(before):
        return render_error_page('Некорректная страница', 'Откройте раздел руководства заново.', 400)
    action = request.form.get('action', '')
    if request.method == 'POST' and action in ('create', 'preview', 'request', 'decline'):
        source = client_source(request.remote_addr, request.headers.get('X-Forwarded-For', ''), TRUSTED_AUTH_PROXIES)
        retry = reserve_supervision_attempt(get_db, SECRET_KEY, user['id'], source)
        if retry:
            return render_collaboration_page(user, 'Руководитель проекта', '<p><a href="/supervision">Вернуться к приглашениям</a></p>',
                error=f'Слишком много попыток. Повторите через {retry} сек.', status=429)[0], 429, {'Retry-After': str(retry)}
    error, status, code, preview = '', 200, None, None
    with closing(get_db()) as conn:
        context = None
        if selected_id is not None:
            context = conn.execute('''SELECT p.id,p.name,p.owner_id FROM projects p WHERE p.id=?
                AND (p.owner_id=? OR EXISTS(SELECT 1 FROM project_members m WHERE m.project_id=p.id AND m.user_id=?))''',
                (selected_id, user['id'], user['id'])).fetchone()
            if context is None:
                return render_error_page('Нет доступа', 'Вы не участвуете в этом проекте.', 403)
        try:
            if request.method == 'POST':
                if action == 'create':
                    code = create_invite(conn, user)
                elif action == 'preview':
                    if user['role'] != 'student':
                        raise PermissionError('Приглашение принимает ученик-владелец.')
                    raw_code = request.form.get('code', '').strip()
                    preview = (preview_invite(conn, raw_code), raw_code)
                elif action == 'request':
                    request_connection(conn, user, request.form.get('code', '').strip(), form_database_id(request.form.get('project_id')))
                    flash('Проект подтверждён. Учитель должен принять сопровождение; при смене также нужны согласия текущих учителей.')
                    return redirect('/supervision')
                elif action in ('revoke', 'decline'):
                    invitation_action(conn, user, request.form)
                    flash('Приглашение отозвано или отклонено. Доступ к проектам не изменён.')
                    return redirect('/supervision')
                elif action == 'end':
                    request_end(conn, user, form_database_id(request.form.get('project_id')))
                    flash('Запрос завершения создан. До всех согласований руководитель и доступ сохраняются.')
                    return redirect('/supervision')
                elif action in ('approve', 'reject', 'cancel'):
                    flash(respond_request(conn, user, request.form))
                    return redirect('/supervision')
                else:
                    raise ValueError('Выберите действие в актуальной форме.')
        except (PermissionError, ValueError) as exc:
            conn.rollback()
            error, status = str(exc), 403 if isinstance(exc, PermissionError) else 400
        body = render_hub(conn, user, csrf_token(), before=before, preview=preview, code=code, context=context)
    return render_collaboration_page(user, 'Руководитель проекта', body, error=error, status=status,
                                     back_url=f'/project/{selected_id}' if context else None,
                                     back_label='К обзору проекта' if context else None)


def render_unsaved_result(form, user, target, defense=False):
    """Only escaped, bounded work fields; never tokens or a stale editable form."""
    fields = [('teacher_comment', 'Комментарий учителя', 2000)] if user['role'] == 'teacher' else (
        [('video_url', 'Ссылка на запись', 2000), ('description', 'Описание выступления', 2000)] if defense else
        [('result', 'Результат этапа', 5000), ('presentation_url', 'Ссылка на презентацию', 2000)])
    if user['role'] == 'student' and not defense:
        evidence = [key for key in form if key.startswith('evidence_note_') and form.get(key)]
        fields.extend((key, 'Пояснение к критерию', project_criteria.NOTE_LIMIT)
                      for key in evidence[:project_criteria.MAX_CRITERIA])
    content = ''
    for key, label, limit in fields:
        value = form.get(key, '')
        if value:
            content += f'<strong>{label}</strong><pre tabindex="0">{escape(value[:limit])}</pre>'
            if len(value) > limit:
                content += f'<p>Показаны первые {limit} символов: превышен допустимый размер поля.</p>'
    if not content:
        return ''
    return f'''<aside class="journey-feedback unsaved-result" aria-label="Несохранённый ввод"><strong>Ваш ввод не сохранён</strong>
        <p>Результат уже изменён или недоступен для редактирования. Скопируйте свой текст перед обновлением страницы,
        сравните с актуальной версией и повторите действие только если оно доступно. Этот текст не подставлен в новую форму.</p>
        <details><summary data-ui-icon="link">Показать текст для копирования</summary>{content}</details>
        <a href="{target}">Открыть актуальную версию {icon('arrow')}</a></aside>'''


def render_collaboration_page(user, title, body, project_id=None, error="", status=200, back_url=None, back_label=None, *, active=None):
    messages = ''.join(notice(message) for message in get_flashed_messages())
    back = f'<a class="back" href="/project/{project_id}">{icon('arrow-left')} К обзору проекта</a>' if project_id else f'<a class="back" href="{project_list_url(user['role'])}">{icon('arrow-left')} К моим проектам</a>'
    if back_url:
        back = f'<a class="back" href="{escape(back_url, quote=True)}">{icon('arrow-left')} {escape(back_label or "Назад")}</a>'
    error_html = notice(error, error=True) if error else ''
    return render_page(PAGE_STYLE + f'''<link rel="stylesheet" href="/static/teamwork.css"><div class="container">{render_header(user)}
        <main class="team-page">{back}<h1>{escape(title)}</h1>{project_navigation(project_id, active or request.path.rsplit('/', 1)[-1]) if project_id else ""}{messages}{error_html}{body}</main></div>'''), status


@app.route('/skills', methods=['GET','POST'])
@login_required
def skill_profile():
    user = get_current_user()
    if user['role'] != 'student':
        return render_error_page('Нет доступа', 'Учебный профиль предназначен для учеников.', 403)
    token = collaboration_token()
    conn = get_db()
    error, status = '', 200
    try:
        if request.method == 'POST':
            try:
                save_profile(conn, user['id'], request.form)
                flash('Учебный профиль сохранён.')
                return redirect('/skills')
            except ValueError as exc:
                error, status = str(exc), 400
        body = render_skill_profile(profile_for(conn, user['id']), token, request.form if error else None)
    finally:
        conn.close()
    return render_collaboration_page(user, 'Мои навыки и направление', body, error=error, status=status,
                                     back_url='/profile', back_label='К профилю')


@app.route('/teams')
@login_required
def teams_directory():
    user = get_current_user()
    token = collaboration_token()
    filters = {key: request.args.get(key,'').strip()[:100] for key in ('q','skill','direction','class_name')}
    conn = get_db()
    try:
        candidates = directory(conn,user['id'],query=filters['q'],direction=filters['direction'],class_name=filters['class_name'],skill=filters['skill'])
        projects = conn.execute("SELECT p.id,p.name FROM projects p JOIN users u ON u.id=p.owner_id WHERE p.owner_id=? AND u.role='student' ORDER BY p.id DESC",(user['id'],)).fetchall()
        invitations = conn.execute("""SELECT i.*,p.name AS project_name,u.username AS sender_name FROM team_invitations i
            JOIN projects p ON p.id=i.project_id JOIN users u ON u.id=i.sender_id
            WHERE i.invitee_id=? AND i.state='pending' ORDER BY i.id DESC""",(user['id'],)).fetchall()
        body = render_directory(candidates,projects,invitations,token,filters,user['role']=='student')
    finally:
        conn.close()
    return render_collaboration_page(user,'Участники и приглашения',body,
                                     back_url='/teacher' if user['role'] == 'teacher' else '/',
                                     back_label='К кабинету' if user['role'] == 'teacher' else 'На главную')


@app.route('/teams/invite', methods=['POST'])
@login_required
def send_team_invitation():
    user = get_current_user()
    if user['role'] != 'student':
        return render_error_page('Нет доступа', 'Команду формирует ученик-владелец проекта.', 403)
    conn = get_db()
    try:
        try:
            invite_student(conn,user['id'],request.form)
        except ValueError as exc:
            return render_collaboration_page(user,'Приглашение не отправлено',f'<a class="back" href="/teams">{icon('arrow-left')} В каталог участников</a>',error=str(exc),status=400)
    finally:
        conn.close()
    flash('Приглашение отправлено. Ученик получит доступ к проекту после принятия.')
    return redirect('/teams')


@app.route('/teams/invitations/<int:invitation_id>/respond',methods=['POST'])
@login_required
def answer_team_invitation(invitation_id):
    user = get_current_user()
    if user['role'] != 'student':
        return render_error_page('Нет доступа','Приглашения в команды адресованы ученикам.',403)
    conn = get_db()
    try:
        try:
            pid = respond_to_invitation(conn,invitation_id,user['id'],request.form.get('action'))
        except PermissionError as exc:
            return render_error_page('Нет доступа',str(exc),403)
        except ValueError as exc:
            return render_collaboration_page(user,'Приглашение не обработано',f'<a class="back" href="/teams">{icon('arrow-left')} К приглашениям</a>',error=str(exc),status=400)
    finally:
        conn.close()
    accepted = request.form.get('action') == 'accept'
    flash('Вы присоединились к команде проекта.' if accepted else 'Приглашение отклонено.')
    return redirect(f'/project/{pid}/team' if accepted else '/teams')


@app.route('/project/<int:project_id>/team',methods=['GET','POST'])
@login_required
def project_team(project_id):
    user = get_current_user()
    name = get_project_name(project_id)
    if name is None:
        return render_error_page('Нет доступа','Вы не участвуете в этом проекте.',403)
    owner = is_project_owner(project_id)
    if request.method == 'POST' and not owner:
        return render_error_page('Нет доступа','Управлять составом и ролями может только владелец проекта.',403)
    token = collaboration_token()
    conn = get_db()
    error, status = '',200
    try:
        if request.method == 'POST':
            try:
                change_team(conn,project_id,user['id'],request.form)
                flash('Команда обновлена.')
                return redirect(f'/project/{project_id}/team')
            except PermissionError as exc:
                return render_error_page('Нет доступа', str(exc), 403)
            except ValueError as exc:
                conn.rollback()
                error,status = str(exc),400
        body = render_team(conn,project_id,owner,token)
        if owner:
            body += f'<section class="card"><h2>Управление составом</h2><p>Добавление по логину, удаление участников и управление руководителем.</p><a class="action-link" href="/project/{project_id}#project-members">Открыть управление командой {icon('arrow')}</a></section>'
    finally:
        conn.close()
    return render_collaboration_page(user,f'Команда · {name}',body,project_id,error,status)


@app.route('/project/<int:project_id>/history')
@login_required
def project_work_history(project_id):
    user = get_current_user()
    name = get_project_name(project_id)
    if name is None:
        return render_error_page('Нет доступа', 'Вы не участвуете в этом проекте.', 403)
    try:
        work, page = history_parameters(request.args)
        entry = form_database_id(request.args['entry']) if 'entry' in request.args else None
    except ValueError as exc:
        return render_error_page('История работ', str(exc), 400)
    conn = get_db()
    try:
        try:
            history = load_history(conn, project_id, work, page, entry=entry)
        except LookupError as exc:
            return render_error_page('Запись недоступна', str(exc), 404)
        if user['role'] == 'teacher':
            ids = [row['id'] for row in history['items'] if row['kind'] == 'stage' and row['event'] == 'submit']
            history['analyses'] = submission_analysis.saved_reports(conn, ids, user['id'])
        history['criterion_notes'] = project_criteria.history_notes(conn, [row['id'] for row in history['items']])
        body = render_history(project_id, history, work)
    finally:
        conn.close()
    return render_collaboration_page(user, f'История работ · {name}', body, project_id)


@app.route('/project/<int:project_id>/criteria', methods=['GET', 'POST'])
@login_required
def project_criteria_page(project_id):
    user = get_current_user()
    if not valid_database_id(project_id):
        return render_error_page('Проект недоступен', 'Откройте проект из своего кабинета.', 404)
    error, status = '', 200
    base = f'/project/{project_id}/criteria'
    with closing(get_db()) as conn:
        project_row = get_project_details(project_id, connection=conn)
        if project_row is None:
            return render_error_page('Нет доступа', 'Вы не участвуете в этом проекте.', 403)
        if request.method == 'POST':
            try:
                project_criteria.configure(conn, project_id, user, request.form)
                flash('Критерии проекта обновлены.')
                return redirect(f'{base}?stage={request.form["number"]}')
            except PermissionError as exc:
                return render_error_page('Нет доступа', str(exc), 403)
            except ValueError as exc:
                error, status = str(exc), 400
        selected = request.values.get('number' if request.method == 'POST' else 'stage', '')
        stages = get_stages(conn, project_id)
        _, current = stage_summary(stages)
        if current and current['state'] == 'review':
            current['tracked_submission'] = project_criteria.submitted_history_id(conn, project_id, current)
        number = int(selected) if selected in ('1', '2', '3', '4', '5') else current['number'] if current else 5
        body = project_criteria.render_manage(project_id, project_criteria.load(conn, project_id), stages,
                                               user['role'] == 'teacher', csrf_token(), number)
    return render_collaboration_page(user, 'Критерии проекта', body, project_id, error, status)


@app.route('/project/<int:project_id>/passport', methods=['GET', 'POST'])
@app.get('/project/<int:project_id>/passport/<int:passport_id>')
@login_required
def project_passport_page(project_id, passport_id=None):
    user = get_current_user()
    if not valid_database_id(project_id):
        return render_error_page('Проект недоступен', 'Откройте проект из своего кабинета.', 404)
    error, status = '', 200
    with closing(get_db()) as conn:
        project_row = get_project_details(project_id, connection=conn)
        if project_row is None:
            return render_error_page('Нет доступа', 'Вы не участвуете в этом проекте.', 403)
        if request.method == 'POST':
            try:
                if request.form.get('action') != 'save':
                    raise ValueError('Выберите действие в паспорте проекта.')
                version_id, created = project_passport.save(conn, project_id, user)
                flash('Версия для защиты сохранена.' if created else 'Такая версия уже сохранена.')
                return redirect(f'/project/{project_id}/passport/{version_id}')
            except PermissionError as exc:
                return render_error_page('Нет доступа', str(exc), 403)
            except ValueError as exc:
                error, status = str(exc), 400
        saved, history = None, ()
        page = bounded_page(request.args.get('page', '1'))
        if passport_id is None:
            data = project_passport.assemble(conn, project_id, project_row['name'])
            history = project_passport.versions(conn, project_id, page)
        else:
            saved = project_passport.saved_version(conn, project_id, passport_id) if valid_database_id(passport_id) else None
            if saved is None:
                return render_error_page('Версия недоступна', 'Откройте список версий паспорта проекта.', 404)
            data = json.loads(saved['snapshot'])
        body = project_passport.render(project_id, data, csrf_token(), user['role'] == 'student', history, page, saved)
    return render_collaboration_page(user, 'Паспорт проекта', body, project_id, error, status, active='passport')


@app.route('/project/<int:project_id>/preparation', methods=['GET', 'POST'])
@login_required
def project_defense_preparation(project_id):
    user = get_current_user()
    name = get_project_name(project_id)
    if name is None:
        return render_error_page('Нет доступа', 'Вы не участвуете в этом проекте.', 403)
    if request.method == 'POST' and user['role'] != 'student':
        return render_error_page('Нет доступа', 'План выступления заполняют ученики проекта.', 403)
    error, status, submitted = '', 200, None
    with closing(get_db()) as conn:
        if request.method == 'POST':
            try:
                save_plan(conn, project_id, user, request.form)
                flash('План выступления сохранён. Он доступен команде и руководителю.')
                return redirect(f'/project/{project_id}/preparation')
            except ValueError as exc:
                if not participant(conn, project_id, user['id']):
                    return render_error_page('Нет доступа', 'Вы больше не участвуете в этом проекте.', 403)
                error, status, submitted = str(exc), 400, request.form
        body = render_preparation(project_id, user, plan_for(conn, project_id), get_stages(conn, project_id),
                                  defense_for(conn, project_id), csrf_token(), submitted)
    return render_collaboration_page(user, f'Подготовка к защите · {name}', body, project_id, error, status)


@app.route('/project/<int:project_id>/defense',methods=['GET','POST'])
@login_required
def project_video_defense(project_id):
    user = get_current_user()
    name = get_project_name(project_id)
    if name is None:
        return render_error_page('Нет доступа','Вы не участвуете в этом проекте.',403)
    token = collaboration_token()
    conn = get_db()
    error,status,submitted = '',200,None
    try:
        if request.method == 'POST':
            try:
                flash(change_defense(conn,project_id,user,request.form))
                return redirect(f'/project/{project_id}/defense')
            except ValueError as exc:
                error,status = str(exc),400
        record = defense_for(conn,project_id)
        editable = record['state'] in ('draft', 'returned') if user['role'] == 'student' else record['state'] == 'submitted'
        if error and editable and request.form.get('revision') == str(record['revision']):
            submitted = request.form
        body = render_defense(record,user,token,submitted,has_teacher=has_project_teacher(conn, project_id))
        if error and submitted is None:
            body = render_unsaved_result(request.form, user, f'/project/{project_id}/defense', defense=True) + body
        body = '<link rel="stylesheet" href="/static/project-workspace.css?v=20261118-home-settings">' + body
    finally:
        conn.close()
    return render_collaboration_page(user,f'Видеозащита · {name}',body,project_id,error,status)


@app.route("/project/<int:project_id>/stages", methods=["GET", "POST"])
@login_required
def project_stage_page(project_id):
    if request.method in ('GET', 'HEAD'):
        return project(project_id, work_mode=True)

    user = get_current_user()
    project_name = get_project_name(project_id)
    if project_name is None:
        return render_error_page("Нет доступа", "Вы не участвуете в этом проекте.", 403)
    with closing(get_db()) as conn:
        files = request.files.getlist('attachments')
        number = request.form.get('number', '')
        editor_url = f'/next/project/{project_id}?stage={number}'
        inline_editor = number in ('1', '2', '3', '4', '5') and request.form.get('return_to') == editor_url
        try:
            attachments = read_uploads(files) if user['role'] == 'student' and request.form.get('action') == 'submit' else ()
            message = change_stage(conn, project_id, user, request.form, attachments=attachments)
            flash(message)
            return redirect(editor_url if inline_editor else board_return(project_id, request.form.get("return_to"), default=f"/project/{project_id}/stages"))
        except ValueError as exc:
            error = str(exc)
        stages = get_stages(conn, project_id)
        _, current = stage_summary(stages)
        submitted = request.form
        editable = current is not None and (current['state'] in ('todo', 'progress') if user['role'] == 'student' else current['state'] == 'review')
        if not editable or submitted.get("number") != str(current["number"]) or submitted.get("revision") != str(current["revision"]):
            submitted = None
    unsaved = render_unsaved_result(request.form, user, f'/project/{project_id}/stages') if submitted is None else ''
    upload_names = tuple((file.filename or '')[:150] for file in files if file.filename)
    if inline_editor:
        response = app.make_response(app.view_functions['linear_project'](
            project_id, submitted=submitted, error=error, unsaved=unsaved, upload_names=upload_names))
        if response.status_code == 200:
            response.status_code = 400
        return response
    response = app.make_response(project(project_id, stage_submitted=submitted, stage_error=error,
                                         work_mode=True, unsaved=unsaved, upload_names=upload_names))
    if response.status_code == 200:
        response.status_code = 400
    return response


@app.get('/project/<int:project_id>/attachments/<int:attachment_id>')
@app.get('/project/<int:project_id>/attachments/<int:attachment_id>/preview', defaults={'preview': True})
@login_required
def download_submission_attachment(project_id, attachment_id, preview=False):
    if not valid_database_id(project_id) or not valid_database_id(attachment_id):
        return render_error_page('Файл недоступен', 'Откройте файл из истории сдачи.', 404)
    user = get_current_user()
    with closing(get_db()) as conn:
        row = readable_attachment(conn, project_id, attachment_id, user['id'])
        notes = material_notes.stage_notes(conn, project_id, row) if preview and row else []
    if row is None:
        return render_error_page('Файл недоступен', 'Откройте файл из истории сдачи.', 404)
    if preview:
        number = request.args.get('page', '1')
        if not number.isascii() or not number.isdecimal() or len(number) > 6 or int(number) < 1:
            return render_error_page('Страница недоступна', 'Откройте просмотр из истории сдачи.', 404)
        page = int(number)
        content, image, available = preview_content(row['filename'], bytes(row['content']), page)
        ticket = ''
        if available and user['role'] == 'teacher':
            ticket = URLSafeSerializer(SECRET_KEY, salt='material-note').dumps(
                [project_id, attachment_id, user['id'], page, bool(image), secrets.token_hex(16)])
        body = render_template('material_preview.html', file=row, pid=project_id, user=user, page=page,
                               content=content, image=image, ticket=ticket, notes=notes, csrf=csrf_token(),
                               path=f'/project/{project_id}/attachments/{attachment_id}')
        return render_page(PAGE_STYLE + f'<div class="container">{render_header(user)}{body}</div>',
                           title='Просмотр файла · M-Flow')
    response = send_file(BytesIO(row['content']), mimetype='application/octet-stream', as_attachment=True,
                         download_name=row['filename'], conditional=False, etag=False)
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['Content-Security-Policy'] = "sandbox; default-src 'none'"
    return response


@app.post('/project/<int:project_id>/attachments/<int:attachment_id>/notes')
@login_required
def change_material_note(project_id, attachment_id):
    user = get_current_user()
    if user['role'] != 'teacher':
        return render_error_page('Нет доступа', 'Замечания оставляет учитель проекта.', 403)
    if not valid_database_id(project_id) or not valid_database_id(attachment_id):
        return render_error_page('Файл недоступен', 'Откройте файл из истории сдачи.', 404)
    with closing(get_db()) as conn:
        begin_project_write(conn, project_id)
        file = readable_attachment(conn, project_id, attachment_id, user['id'])
        if not file:
            return render_error_page('Файл недоступен', 'Откройте файл из истории сдачи.', 404)
        try:
            if request.form.get('action') == 'resolve':
                note = form_database_id(request.form.get('note'))
                material_notes.resolve(conn, project_id, file, user['id'], note)
                target = material_notes.link(project_id, attachment_id, 1, note)
            else:
                try:
                    pid, aid, uid, page, visual, key = URLSafeSerializer(SECRET_KEY, salt='material-note').loads(request.form.get('ticket', ''))
                except BadData:
                    raise ValueError('Откройте страницу файла ещё раз.') from None
                if (pid, aid, uid) != (project_id, attachment_id, user['id']):
                    raise ValueError('Откройте страницу нужного файла.')
                target = material_notes.add(conn, pid, file, uid, page, visual, key, request.form)
            conn.commit()
        except ValueError as exc:
            return render_error_page('Замечание не сохранено', str(exc), 400)
    return redirect(target)


@app.route("/project/<int:project_id>/assessment", methods=["GET", "POST"])
@login_required
def project_assessment(project_id):
    user = get_current_user()
    project_name = get_project_name(project_id)
    if project_name is None:
        return render_error_page("Нет доступа", "Вы не участвуете в этом проекте.", 403)
    is_teacher = user["role"] == "teacher"
    if request.method == "POST" and not is_teacher:
        return render_error_page("Нет доступа", "Оценивать проекты может только учитель.", 403)
    token = csrf_token()
    conn = get_db()
    class_params = ''
    class_back = ''
    try:
        classroom = assignments.classroom_context(conn, user, request.args)
        if classroom:
            if not assignments.project_in_classroom(conn, classroom, project_id):
                raise PermissionError('Проект не относится к выбранному классу или заданию.')
            class_params = '&' + urlencode(classroom['params'])
            class_back = f'<a class="action-link" href="{escape(assignments.classroom_return_url(classroom), quote=True)}">К {"заданию" if classroom["assignment"] else "классу"}</a>'
    except (ValueError, PermissionError) as exc:
        conn.close()
        denied = isinstance(exc, PermissionError)
        return render_error_page('Нет доступа' if denied else 'Некорректный фильтр', str(exc), 403 if denied else 400)
    students = conn.execute("""
        SELECT id, username FROM users WHERE role = 'student' AND (
            id IN (SELECT user_id FROM project_members WHERE project_id = ?)
            OR id = (SELECT owner_id FROM projects WHERE id = ?)) ORDER BY username
        """, (project_id, project_id)).fetchall()
    if classroom and classroom['assignment']:
        classroom_students = {row['student_id'] for row in assignments.progress_rows(
            conn, classroom['group'], classroom['assignment'], user) if row['project_id'] == project_id}
        students = [student for student in students if student['id'] in classroom_students]
    error = ""
    status = 200
    content = ""
    if is_teacher and students:
        raw_id = request.form.get("student_id") if request.method == "POST" else request.args.get("student_id", str(students[0]["id"]))
        selected = next((student for student in students if str(student["id"]) == raw_id), None)
        if selected is None:
            conn.close()
            return render_error_page("Ученик не найден", "Выберите ученика этого проекта.", 400)
        row = conn.execute("SELECT * FROM project_assessments WHERE project_id=? AND student_id=? AND teacher_id=?",
                           (project_id, selected["id"], user["id"])).fetchone()
        scores = load_scores(row)
        student_name = row["student_name"] if row else selected["username"]
        note = row["note"] if row else ""
        version = request.form.get('assessment_version', '') if request.method == 'POST' else assessment_version(row)
        stale_assessment = False
        if request.method == "POST":
            student_name = request.form.get("student_name", "").strip()
            note = request.form.get("note", "").strip()
            action = request.form.get("action", "")
            try:
                if action not in ("draft", "published"):
                    raise ValueError("Выберите сохранение черновика или публикацию.")
                if not student_name or len(student_name) > 100:
                    raise ValueError("Укажите ФИО ученика (до 100 символов).")
                if len(note) > 1000:
                    raise ValueError("Примечание должно содержать не больше 1000 символов.")
                scores = parse_scores(request.form, publish=action == "published")
                if len(version) != 64 or any(c not in '0123456789abcdef' for c in version):
                    stale_assessment = True
                    raise ValueError('Форма оценивания устарела. Откройте сохранённую оценку перед повторным сохранением; ваш ввод остался ниже.')
                begin_project_write(conn, project_id)
                if not participant(conn, project_id, user['id']):
                    conn.rollback()
                    conn.close()
                    return render_error_page('Нет доступа', 'Сопровождение завершено. Новые оценки в этом проекте недоступны.', 403)
                if not participant(conn, project_id, selected['id']):
                    raise ValueError('Состав проекта изменился. Обновите страницу и выберите действующего участника.')
                # Re-read under the same project lock as other review mutations.
                previous = conn.execute('SELECT * FROM project_assessments WHERE project_id=? AND student_id=? AND teacher_id=?',
                                        (project_id, selected['id'], user['id'])).fetchone()
                changed = (previous is None or previous['state'] != action or previous['note'] != note
                           or previous['student_name'] != student_name or load_scores(previous) != scores
                           or previous['rubric_version'] != RUBRIC_VERSION)
                if changed and version != assessment_version(previous):
                    row, stale_assessment = previous, True
                    raise ValueError('Оценка уже изменена в другой вкладке. Ваши баллы и примечание не сохранены и остались ниже для сравнения.')
                if changed:
                    conn.execute("""INSERT INTO project_assessments
                        (project_id, student_id, teacher_id, student_name, rubric_version, scores_json, note, state)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(project_id, student_id, teacher_id) DO UPDATE SET
                        student_name=excluded.student_name, rubric_version=excluded.rubric_version,
                        scores_json=excluded.scores_json, note=excluded.note, state=excluded.state,
                        updated_at=CAST(CURRENT_TIMESTAMP AS TEXT)""",
                        (project_id, selected["id"], user["id"], student_name, RUBRIC_VERSION,
                         json.dumps(scores), note, action))
                if action == 'published' and changed:
                    total, grade = summarize(scores)
                    notify(conn, project_id, 'assessment:' + secrets.token_hex(16),
                           'Оценка проекта опубликована',
                           f'Баллы: {total} / {MAX_SCORE}. Оценка: {grade}.' + (f' {note}' if note else ''),
                           f'/project/{project_id}/assessment', [selected['id']])
                conn.commit()
                conn.close()
                flash("Оценка опубликована." if action == "published" else "Черновик сохранён. Ученику он не виден.")
                return redirect(f"/project/{project_id}/assessment?student_id={selected['id']}{class_params}")
            except ValueError as exc:
                conn.rollback()
                error = str(exc)
                status = 400
                # Keep valid entered values without treating missing criteria as zero.
                scores = {key: int(request.form[f"criterion_{key}"]) if request.form.get(f"criterion_{key}") in
                          {str(v) for v in range(maximum + 1)} else None for key, _, maximum in CRITERIA}
            except Exception:
                conn.rollback()
                conn.close()
                raise
        class_suffix = escape(class_params, quote=True)
        links = " ".join(f'<a class="assessment-person" href="?student_id={s["id"]}{class_suffix}" aria-current="{str(s["id"] == selected["id"]).lower()}">{escape(s["username"])}</a>' for s in students)
        fields = ""
        for key, label, maximum in CRITERIA:
            options = '<option value="">Не оценено</option>' + "".join(
                f'<option value="{v}" {"selected" if scores.get(key) == v else ""}>{v}</option>' for v in range(maximum + 1))
            fields += f'<tr><td data-label="Критерий">{key}. {escape(label)}</td><td data-label="Максимум">{maximum}</td><td data-label="Баллы"><select name="criterion_{key}" aria-label="{escape(label)}">{options}</select></td></tr>'
        total, grade = summarize(scores)
        state = ("Опубликована" if row["state"] == "published" else "Черновик") if row else "Ещё не сохранена"
        saved = f'{state} · {format_timestamp(row["updated_at"])}' if row else state
        conflict = (f'<p class="assessment-conflict"><a class="action-link" href="/project/{project_id}/assessment?student_id={selected["id"]}{class_suffix}" target="_blank" rel="noopener noreferrer">Открыть сохранённую оценку {icon("external")}</a> Сравните версии в двух вкладках и перенесите нужные изменения.</p>' if stale_assessment else '')
        blocked = 'disabled' if stale_assessment else ''
        content = f"""<nav class="assessment-people">{links}</nav><section class="card">
            <h2>Оценивание: {escape(selected['username'])}</h2><p>{saved}</p>{conflict}
            <form method="post" id="assessment-form" data-guard-draft data-draft-unsaved="{int(request.method == 'POST')}">
                <input type="hidden" name="student_id" value="{selected['id']}">
                <input type="hidden" name="csrf_token" value="{token}">
                <input type="hidden" name="assessment_version" value="{escape(version, quote=True)}">
                <label>ФИО ученика<input name="student_name" maxlength="100" required value="{escape(student_name, quote=True)}"></label>
                <div class="assessment-table"><table><thead><tr><th>Критерий</th><th>Максимум</th><th>Баллы</th></tr></thead><tbody>{fields}</tbody></table></div>
                <p id="assessment-total" aria-live="polite">Итого: {total} / {MAX_SCORE} · Оценка: {grade if grade is not None else 'не все критерии заполнены'}</p>
                <label>Примечание учителя<textarea name="note" maxlength="1000" rows="4">{escape(note)}</textarea></label>
                <p>Черновик виден только вам. Публикация открывает оценку ученику. Сохранение опубликованной оценки как черновика снова скроет её.</p>
                <div class="assessment-actions"><button name="action" value="draft" type="submit" data-ui-icon="save" {blocked}>Сохранить черновик</button><button name="action" value="published" type="submit" data-ui-icon="check" {blocked}>Опубликовать оценку</button></div>
            </form></section>"""
    elif is_teacher:
        if request.method == "POST":
            conn.close()
            return render_error_page("Ученик не найден", "В проекте нет учеников для оценивания.", 400)
        content = '<section class="card"><h2>Пока нет учеников</h2><p>Добавьте учеников в участники проекта, чтобы выставлять им баллы.</p></section>'
    else:
        rows = conn.execute("""SELECT a.*, u.username AS teacher_name FROM project_assessments a
            JOIN users u ON u.id=a.teacher_id WHERE a.project_id=? AND a.student_id=? AND a.state='published'
            ORDER BY a.updated_at DESC, a.teacher_id""", (project_id, user["id"])).fetchall()
        for row in rows:
            scores = load_scores(row)
            total, grade = summarize(scores)
            fields = "".join(f'<tr><td data-label="Критерий">{escape(label)}</td><td data-label="Баллы">{scores.get(key)} / {maximum}</td></tr>' for key, label, maximum in CRITERIA)
            content += f'''<section class="card"><h2>{escape(row['student_name'])}</h2>
                <p>Учитель: {escape(row['teacher_name'])} · {format_timestamp(row['updated_at'])}</p>
                <div class="assessment-table"><table><thead><tr><th>Критерий</th><th>Баллы</th></tr></thead><tbody>{fields}</tbody></table></div>
                <h3>Итого: {total} / {MAX_SCORE} · Оценка: {grade}</h3><p class="assessment-note">{escape(row['note'] or 'Учитель опубликовал оценку без примечания.')}</p></section>'''
        if not rows:
            content = f'<section class="card"><h2>Оценка ещё не опубликована</h2><p>Здесь появятся ваши баллы и примечание учителя. Приём этапов и видеозащиты не выставляет баллы автоматически. Дождитесь публикации учителем; оценки других участников здесь не показываются.</p><a href="/project/{project_id}">Посмотреть следующий шаг {icon('arrow')}</a></section>'
    conn.close()
    messages = "".join(f'<p role="status">{escape(message)}</p>' for message in get_flashed_messages())
    return render_page(PAGE_STYLE + f'''<link rel="stylesheet" href="/static/assessment.css">
        <div class="app">{render_header(user)}<main class="main-content assessment-page">
        <a class="back" href="/project/{project_id}">{icon('arrow-left')} К обзору проекта</a>{class_back}
        <h1>Оценивание · {escape(project_name)}</h1>{project_navigation(project_id, "assessment")}
        <p>12 критериев · максимум 45 баллов. Шкала: «5» — 39–45, «4» — 30–38, «3» — 21–29, «2» — 0–20.</p>
        {messages}<p role="alert">{escape(error)}</p>{content}</main></div>
        <script src="/static/assessment.js"></script>'''), status


def build_teacher_overview(teacher):

    with closing(get_db()) as conn:
        params = (teacher["id"], teacher["id"])
        scope = """WITH visible_projects AS (
            SELECT id, name, owner_id FROM projects WHERE owner_id=? OR EXISTS (
                SELECT 1 FROM project_members m
                WHERE m.project_id=projects.id AND m.user_id=?
            )
        ) """
        projects = conn.execute(scope + "SELECT id, name, owner_id FROM visible_projects ORDER BY id DESC", params).fetchall()
        if not projects:
            return []

        # Repeat the access scope so inaccessible projects never enter a batch.
        def grouped(sql):
            result = defaultdict(list)
            for row in conn.execute(scope + sql, params):
                result[row["project_id"]].append(row)
            return result

        tasks_by_project = grouped("""
            SELECT t.*, u.username AS assignee_name FROM tasks t
            JOIN visible_projects v ON v.id=t.project_id
            LEFT JOIN users u ON u.id=t.assignee_id
            ORDER BY CASE t.priority WHEN 'urgent' THEN 1 WHEN 'high' THEN 2
                WHEN 'normal' THEN 3 WHEN 'low' THEN 4 ELSE 5 END, t.id""")
        students_by_project = grouped("""
            SELECT m.project_id, u.id, u.username, u.role FROM project_members m
            JOIN visible_projects v ON v.id=m.project_id
            JOIN users u ON u.id=m.user_id WHERE u.role='student'
            ORDER BY u.username""")
        stages_by_project = grouped("""
            SELECT s.*, author.username AS author_name, reviewer.username AS reviewer_name
            FROM project_stages s JOIN visible_projects v ON v.id=s.project_id
            LEFT JOIN users author ON author.id=s.submitted_by
            LEFT JOIN users reviewer ON reviewer.id=s.reviewed_by""")
        defenses_by_project = grouped("""
            SELECT d.project_id, d.state, d.revision, d.updated_at, a.username AS author_name
            FROM project_defenses d JOIN visible_projects v ON v.id=d.project_id
            LEFT JOIN users a ON a.id=d.author_id""")
        reports_by_project = grouped("""
            SELECT t.project_id, r.id, r.task_id, r.body, r.created_at, u.username
            FROM tasks t JOIN visible_projects v ON v.id=t.project_id
            JOIN task_updates r ON r.id=(
                SELECT MAX(latest.id) FROM task_updates latest WHERE latest.task_id=t.id
            )
            JOIN users u ON u.id=r.user_id ORDER BY r.id DESC""")
    today = business_today()
    overview = []

    for project_row in projects:

        pid = project_row["id"]
        completed_stages, current_stage = stage_summary(stages_from_rows(stages_by_project[pid]))
        video_defense = (defenses_by_project[pid][0] if defenses_by_project[pid]
                         else {"revision": 0})
        needs_review = bool(current_stage and current_stage['state'] == 'review') or bool(video_defense['revision'] and video_defense['state'] == 'submitted')
        tasks = tasks_by_project[pid]
        students = students_by_project[pid]

        stats = {
            student["id"]: {
                "id": student["id"],
                "name": student["username"],
                "total": 0,
                "done": 0,
                "overdue": 0,
            }
            for student in students
        }

        counts = {"todo": 0, "progress": 0, "done": 0, "overdue": 0,
                  "soon": 0, "unassigned": 0}
        attention = []

        for task in tasks:

            status = task["status"] if task["status"] in ("todo", "progress", "done") else "todo"
            counts[status] += 1

            due = deadline_info(task['deadline'], status, today)
            days_left = due['days']
            is_overdue = due['state'] == 'overdue'

            if is_overdue:
                counts["overdue"] += 1
            if status != "done" and days_left is not None and 0 <= days_left <= 3:
                counts["soon"] += 1
            if status != "done" and task["assignee_id"] not in stats:
                counts["unassigned"] += 1

            student_stat = stats.get(task["assignee_id"])

            if student_stat is not None:
                student_stat["total"] += 1
                if status == "done":
                    student_stat["done"] += 1
                if is_overdue:
                    student_stat["overdue"] += 1

            if status == "done":
                continue

            reasons = []

            if is_overdue:
                reasons.append(deadline_text(due))
            elif days_left is not None and days_left <= 3:
                reasons.append(deadline_text(due))

            if task["assignee_id"] not in stats:
                reasons.append("нет ответственного")

            if reasons:
                attention.append({
                    "task": task,
                    "reasons": reasons,
                    "sort": days_left if days_left is not None else 9999,
                })

        attention.sort(key=lambda item: item["sort"])

        task_titles = {task["id"]: task["title"] for task in tasks}
        overview.append({
            "id": pid,
            "completed_stages": completed_stages,
            "defense_state": DEFENSE_STATES[video_defense['state']] if video_defense['revision'] else 'Запись ещё не добавлена',
            "defense": dict(video_defense),
            "current_stage": current_stage,
            "name": project_row["name"],
            "total": len(tasks),
            "counts": counts,
            "progress": percent(counts["done"], len(tasks)),
            "students": list(stats.values()),
            "attention": attention,
            "can_manage": False,
            "legacy_owner": project_row['owner_id'] == teacher['id'],
            "needs_review": needs_review,
            "health": (
                "overdue" if counts["overdue"] else
                "attention" if counts["soon"] or counts["unassigned"] or needs_review else
                "done" if tasks and counts["done"] == len(tasks) else
                "empty" if not tasks else "normal"
            ),
            "reports": [
                {"task_id": report["task_id"], "task_title": task_titles[report["task_id"]], "report": report}
                for report in reports_by_project[pid]
            ],
        })

    return overview


def render_attention_task(project_id, item):
    task = item["task"]
    return f'''
        <div class="t-edit">
            <span class="t-title">{escape(task["title"])}</span>
            <span class="t-reason">{escape(" · ".join(item["reasons"]))}</span>
            <a class="back" href="/project/{project_id}#task-{task['id']}">Открыть задачу {icon('arrow')}</a>
        </div>'''


def render_teacher_project(project):

    counts = project["counts"]
    health_labels = {"overdue": "Просрочены задачи", "attention": "Требует внимания",
                     "done": "Задачи завершены", "normal": "Всё по плану", "empty": "Нет задач"}
    health = project["health"]
    stage = project["current_stage"]
    stage_note = (f'Текущий этап {stage["number"]}: {escape(stage["title"])} · {stage_label(stage)}'
                  if stage else 'Все пять этапов приняты учителем')
    access_note = '<span class="t-muted">Проверка результатов · задачами и командой управляет ученик-владелец</span>'
    if project['legacy_owner']:
        options = ''.join(f'<option value="{student["id"]}">{escape(student["name"])}</option>' for student in project['students'])
        access_note += ('<p>Этот старый проект создан учителем. Передайте управление ученику: задания и результаты сохранятся, вы останетесь учителем проекта.</p>'
                       + f'<form method="post" action="/project/{project["id"]}/transfer">{csrf_input()}<label>Ученик-владелец<select name="student_id"><option value="">Выберите ученика</option>{options}</select></label><label>Или логин ученика<input name="student_username" maxlength="30" placeholder="Если ученика пока нет в проекте"></label><button type="submit" data-ui-icon="arrow">Передать проект ученику</button></form>')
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
        attention_html = f'<div class="t-sub">Требуют внимания</div>{items}'

    return f"""
    <section class="t-project">
        <div class="t-project-head">
            <h2>{escape(project["name"])}</h2>
            <span class="teacher-health {health}">{health_labels[health]}</span>
            <a href="/project/{project["id"]}" class="teacher-board-link">Открыть проект {icon('arrow')}</a>
            <a href="/project/{project["id"]}/assessment" class="teacher-board-link">Оценивание {icon('arrow')}</a>
            <a href="/project/{project["id"]}/stages" class="teacher-board-link">Этапы: {project["completed_stages"]}/5 приняты {icon('arrow')}</a>
            <a href="/project/{project["id"]}/team" class="teacher-board-link">Команда {icon('arrow')}</a>
            <a href="/project/{project["id"]}/defense" class="teacher-board-link">Видеозащита {icon('arrow')}</a>
        </div>
        {access_note}
        <p class="t-muted">{stage_note}</p>
        <p class="t-muted">Видеозащита: {project['defense_state']}</p>
        <details class="ui-project-more"><summary>Задачи и прогресс команды</summary><div class="t-chips">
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


@app.route('/teacher/review', methods=['GET', 'POST'])
@login_required
def teacher_review_center():
    user = get_current_user()
    if user['role'] != 'teacher':
        return render_error_page('Нет доступа', 'Центр проверки доступен только учителю.', 403)
    params = dict(q=request.args.get('q', '').strip()[:100],
                  kind=request.args.get('kind', 'all'), sort=request.args.get('sort', 'oldest'))
    if params['kind'] not in review_center.KINDS:
        params['kind'] = 'all'
    if params['sort'] not in review_center.SORTS:
        params['sort'] = 'oldest'
    raw_project = request.args.get('project', '')
    project_id = None
    if raw_project:
        try:
            project_id = int(raw_project)
        except ValueError:
            project_id = None
        if not valid_database_id(project_id):
            return render_error_page('Некорректный фильтр', 'Выберите проект из списка.', 400)
        params['project'] = project_id
    try:
        page = max(1, int(request.args.get('page', '1')))
    except ValueError:
        page = 1
    key = request.args.get('work', '')
    selected_pid = None
    if key:
        try:
            selected_pid = review_center.work_project(key)
        except ValueError as exc:
            return render_error_page('Некорректная ссылка', str(exc), 400)
    error, status, submitted = '', 200, None
    analyze_request = request.method == 'POST' and request.form.get('action') == 'analyze'
    model = submission_analysis.review_model()
    analysis_inputs = None
    with closing(get_db()) as conn:
        try:
            classroom = assignments.classroom_context(conn, user, request.args)
        except ValueError as exc:
            return render_error_page('Некорректный фильтр', str(exc), 400)
        except PermissionError as exc:
            return render_error_page('Нет доступа', str(exc), 403)
        project_scope = assignments.classroom_project_scope(classroom) if classroom else None
        params.update(classroom.get('params', {}))
        for pid in {project_id, selected_pid} - {None}:
            if (not valid_database_id(pid) or (classroom and not assignments.project_in_classroom(conn, classroom, pid))
                    or not participant(conn, pid, user['id'])):
                return render_error_page('Нет доступа', 'Работа недоступна вашему аккаунту.', 403)
        reports = params['kind'] == 'report'
        projects = load_teacher_projects(conn, user['id'], business_today(),
            reports=reports or key.startswith('report-'),
            report_project=project_id if reports and not key else selected_pid if not reports else None,
            project_scope=project_scope)
        metadata = (review_center.submission_index(conn, user['id'], project_scope)
                    if not reports or (key and not key.startswith('report-')) else {})
        queue = review_center.inbox(projects, metadata, params['kind'], params['sort'], page,
                                    params['q'].casefold(), project_id)
        params['page'] = queue['page']
        # Explicit deep links stay stable even when filters or pagination change.
        selected = (next((item for p in projects if p['id'] == selected_pid
                          for item in review_center.entries(p) if item['key'] == key), None)
                    if key else next(iter(queue['items']), None))
        record, context = {}, {}
        if request.method == 'POST' and not analyze_request:
            submitted = request.form
            if not key or selected is None or selected['kind'] == 'report':
                error, status = 'Работа больше не ожидает решения. Обновите очередь; комментарий не сохранён.', 400
            else:
                try:
                    if selected['kind'] == 'stage':
                        # Do not let a forged number apply a decision to another stage.
                        if request.form.get('number') != key.rsplit('-', 1)[-1]:
                            raise ValueError('Ссылка и номер этапа не совпадают. Обновите очередь.')
                        message = change_stage(conn, selected['project_id'], user, request.form)
                    else:
                        message = change_defense(conn, selected['project_id'], user, request.form)
                    flash(message)
                    return redirect(review_center.center_url(params) + '#review-inbox')
                except ValueError as exc:
                    error, status = str(exc), 400
        if selected:
            if not participant(conn, selected['project_id'], user['id']):
                return render_error_page('Нет доступа', 'Доступ к проекту изменился. Работа недоступна вашему аккаунту.', 403)
            selected['submission'] = metadata.get(selected['key'])
            if selected['kind'] == 'report':
                report = conn.execute('SELECT body FROM task_updates WHERE id=?', (int(selected['key'].rsplit('-', 1)[-1]),)).fetchone()
                selected['body'] = report['body'] if report else ''
            if selected['kind'] == 'stage':
                record = next(s for s in get_stages(conn, selected['project_id']) if s['number'] == int(selected['key'].rsplit('-', 1)[-1]))
            elif selected['kind'] == 'defense':
                record = defense_for(conn, selected['project_id'])
            if selected['kind'] != 'report':
                context = review_center.context_for(conn, selected, record)
            if selected['kind'] == 'stage':
                context['criteria'] = project_criteria.load(conn, selected['project_id']).get(record['number'], ())
            history_id = (selected['submission'] or {}).get('history_id') if selected['kind'] == 'stage' else None
            if history_id:
                context['analysis_history_id'] = history_id
                context['analysis_model'] = model
                context['analysis_report'] = submission_analysis.saved_reports(conn, (history_id,), user['id']).get(history_id)
        if analyze_request:
            if not key or not selected or selected['kind'] != 'stage' or not context.get('analysis_history_id'):
                return render_error_page('Сдача изменилась', 'Откройте актуальный этап в очереди проверки.', 409)
            if request.form.get('analysis_version') != str(history_id):
                return render_error_page('Сдача изменилась', 'Откройте актуальную отправку и повторите анализ.', 409)
            if model:
                snapshot = submission_analysis.current_submission(conn, history_id, user['id'])
                if not snapshot:
                    return render_error_page('Сдача изменилась', 'Откройте актуальный этап в очереди проверки.', 409)
                materials = submission_analysis.file_inputs(conn, history_id, context['current_files'])
                terms = submission_analysis.assignment_terms(conn, selected['project_id'], user['id'])
                analysis_inputs = (snapshot, materials, record['title'], STAGE_DESCRIPTIONS[record['number']], terms)
            else:
                status, context['analysis_error'] = 503, 'Локальная модель пока не настроена.'
        connections = review_center.connections_for(conn, user['id']) if not classroom else None
        source = (assignments.classroom_return_url(classroom),
                  classroom['group']['name'],
                  classroom['assignment']['title'] if classroom['assignment'] else '') if classroom else None
    if analysis_inputs:
        report = None
        try:
            titles = tuple(row['title'] for row in context['criteria'])
            report = submission_analysis.analyze(model, *analysis_inputs, stage_criteria=titles)
        except submission_analysis.AnalysisUnavailable as exc:
            status, context['analysis_error'] = 503, str(exc)
        with closing(get_db()) as conn:
            if report is not None:
                begin_project_write(conn, selected['project_id'])
            if (not participant(conn, selected['project_id'], user['id'])
                    or (classroom and not assignments.project_in_classroom(conn, classroom, selected['project_id']))):
                return render_error_page('Нет доступа', 'Доступ к работе изменился.', 403)
            if not submission_analysis.current_submission(conn, history_id, user['id']):
                return render_error_page('Сдача изменилась', 'Откройте актуальную отправку и повторите анализ.', 409)
            if report is not None:
                submission_analysis.save_report(conn, history_id, user['id'], model, report)
                conn.commit()
                return redirect(review_center.center_url(params, key) + '#submission-analysis')
    body = review_center.render_center(projects, queue, selected, record, context, params,
                                      csrf_token(), connections, bool(key), error, submitted, source=source)
    # If the item left the queue, keep a stale comment visible without a new form.
    if error and not selected:
        body = f'<p class="error" role="alert">{escape(error)}</p><aside class="rc-comment"><h2>Ваш комментарий не сохранён</h2><p class="rc-result">{escape(request.form.get("teacher_comment", ""))}</p></aside>' + body
    messages = ''.join(f'<div class="{escape(category, quote=True)}" role="status">{escape(text)}</div>' for category, text in get_flashed_messages(with_categories=True))
    return render_page(PAGE_STYLE + project_criteria.STYLE + '<link rel="stylesheet" href="/static/review-center.css?v=review-desk">'
                       + f'<div class="container workspace">{render_header(user)}<main class="review-center">{messages}{body}</main></div>',
                       title='Центр проверки · M-Flow'), status


@app.route("/teacher")
@login_required
def teacher_cabinet():

    user = get_current_user()

    if user["role"] != "teacher":
        return render_error_page(
            "Нет доступа",
            "Кабинет доступен только учителям.",
            403
        )

    overview = build_teacher_overview(user)

    query = request.args.get("q", "").strip()[:100]
    focus = request.args.get("focus", "all")
    if focus not in ("all", "overdue", "attention", "done", "review"):
        focus = "all"
    kind = request.args.get('kind', 'all')
    kind = kind if kind in WORK_KINDS else 'all'
    sort = request.args.get('sort', 'oldest')
    sort = sort if sort in WORK_SORTS else 'oldest'
    project_filter = request.args.get('project', '')
    project_id = None
    if project_filter:
        try:
            project_id = int(project_filter)
        except ValueError:
            return render_error_page('Некорректный фильтр', 'Выберите проект из списка.', 400)
        if not valid_database_id(project_id):
            return render_error_page('Некорректный фильтр', 'Выберите проект из списка.', 400)
        if project_id not in {p['id'] for p in overview}:
            return render_error_page('Нет доступа', 'Проект недоступен вашему аккаунту.', 403)
    try:
        page = max(1, int(request.args.get('page', '1')))
    except ValueError:
        page = 1
    query_folded = query.casefold()
    visible_projects = [
        project for project in overview
        if project_matches(project, query_folded)
        and (project_id is None or project['id'] == project_id)
        and (focus == "all" or (focus not in ('done', 'review') and project["health"] == focus)
             or focus == 'done' and project['total'] > 0 and project['counts']['done'] == project['total']
             or focus == 'review' and project['needs_review']
             or focus == "attention" and bool(project["attention"]))
    ]
    queue = queue_page(visible_projects, kind, sort, page, query_folded)
    queue_html = render_queue(queue, dict(q=query, focus=focus, kind=kind,
                                         project=project_id, sort=sort), has_projects=bool(overview))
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

    messages = ""

    for category, text in session.pop("_flashes", []):
        messages += f'<div class="{category}">{escape(text)}</div>'

    projects_html = "".join(
        render_teacher_project(project) for project in visible_projects
    ) or ("""
        <div class="empty">
            <h3>Ничего не найдено</h3>
            <p>Измените запрос или <a href="/teacher">сбросьте фильтры</a>.</p>
        </div>
    """ if overview else """
        <div class="empty">
            <h3>Ваше рабочее пространство готово</h3>
            <p>Создайте приглашение в разделе «Руководитель проекта». Владелец подтвердит конкретный проект, затем вы сможете принять его на сопровождение. Здесь появятся доступные вам результаты.</p>
        </div>
    """)

    focus_options = "".join(
        f'<option value="{value}" {"selected" if focus == value else ""}>{label}</option>'
        for value, label in (("all", "Все проекты"), ("overdue", "Просрочены задачи учеников"), ("review", "Ожидают моей проверки"),
                             ("attention", "Требуют внимания"), ("done", "Все задачи выполнены"))
    )
    attention_items = sorted(
        [(project, item) for project in visible_projects for item in project["attention"]
         if focus != 'review' and (focus != 'overdue' or item['task']['status'] != 'done' and item['sort'] < 0)],
        key=lambda pair: pair[1]["sort"]
    )[:6]
    attention_html = "".join(
        f'''<a class="teacher-attention-item" data-urgency="{'overdue' if item['sort'] < 0 else 'upcoming'}" href="/project/{project["id"]}#task-{item["task"]["id"]}">
            <strong>{escape(item["task"]["title"])}</strong>
            <span>{escape(project["name"])} · {escape(" · ".join(item["reasons"]))}</span>
        </a>'''
        for project, item in attention_items
    ) or '<p class="t-muted">В выбранных проектах нет задач, требующих внимания.</p>'
    attention_title = 'Просроченные задачи учеников' if focus == 'overdue' else 'Сроки и назначение задач'

    overdue_class = "warn" if overdue_tasks else ""
    review_count = sum(bool(p['current_stage'] and p['current_stage']['state'] == 'review')
                       + bool(p['defense_state'] == DEFENSE_STATES['submitted']) for p in overview)

    return render_page(
        PAGE_STYLE
        + TEACHER_STYLE
        + '<link rel="stylesheet" href="/static/teacher-queue.css?v=20261014">'
        + f"""
        <div class="container workspace teacher-workspace">
            {render_header(user)}
            <main>
                <section class="teacher-hero workspace-hero">
                    <h1>Кабинет учителя</h1>
                    {('<a class="btn" href="/teacher/review">' + icon('review') + ' Проверить работы</a>') if review_count else ''}
                    <a class="{'action-link' if review_count else 'btn'}" href="/supervision">{icon('link')} Подключить проект</a>
                </section>
                {messages}
                <div class="t-stats">
                    <a class="t-stat" href="/teacher#review-queue"><strong data-review-count="{review_count}">{review_count}</strong><span>На проверке</span></a>
                    <div class="t-stat"><strong>{len(overview)}</strong><span>Проектов</span></div>
                    <div class="t-stat"><strong>{len(student_ids)}</strong><span>Учеников</span></div>
                    <a class="t-stat {overdue_class}" href="/teacher?focus=overdue#task-attention"><strong>{overdue_tasks}</strong><span>Задач просрочено</span></a>
                </div>
                <details class="teacher-signal-strip"><summary>Сводка задач</summary>
                    <span>Выполнено задач: <b>{done_tasks} из {total_tasks}</b> · {percent(done_tasks, total_tasks)}%</span>
                    <span>В ближайшие 3 дня: <b>{soon_tasks}</b></span>
                    <span>Без ответственного: <b>{unassigned_tasks}</b></span>
                    <span>Сроки задач: {TIMEZONE_LABEL}. Ожидание проверки — не просрочка сдачи.</span>
                </details>
                <details class="ui-teacher-filters" {'open' if query or focus != 'all' or kind != 'all' or sort != 'oldest' or project_id is not None or queue['page'] > 1 else ''}><summary data-ui-icon="filter">Поиск и фильтры работ</summary>
                <form class="teacher-filters" method="get">
                    <label>Поиск<input type="search" name="q" value="{escape(query, quote=True)}"
                        aria-label="Поиск проекта, автора или работы" placeholder="Проект, автор или работа"></label>
                    <label><span id="queue-focus-label">Состояние проектов</span><select name="focus" aria-labelledby="queue-focus-label">{focus_options}</select></label>
                    <label><span id="queue-project-label">Проект очереди</span><select name="project" aria-labelledby="queue-project-label">{project_options}</select></label>
                    <label><span id="queue-kind-label">Тип работы</span><select name="kind" aria-labelledby="queue-kind-label">{kind_options}</select></label>
                    <label><span id="queue-sort-label">Порядок отправки работ</span><select name="sort" aria-labelledby="queue-sort-label">{sort_options}</select></label>
                    <button type="submit" data-ui-icon="filter">Показать</button>
                    <a href="/teacher" class="back">Сбросить</a>
                </form></details>
                <div class="teacher-dashboard-grid">
                    <section class="teacher-panel review-panel" id="review-queue"><h2>Очередь работ</h2>{queue_html}</section>
                    <section class="teacher-panel" id="task-attention"><h2>{attention_title}</h2>{attention_html}</section>
                </div>
                {cabinet_shortcuts(teacher=True)}
                <details class="ds-teacher-projects" id="teacher-projects"><summary>Проекты учеников</summary><div class="section-title">
                    <span class="t-muted">Показано {len(visible_projects)} из {len(overview)}</span></div>
                {projects_html}</details>
                <details class="teacher-panel ds-guide"><summary>Как подключиться к проекту</summary><p>Передайте код ученику. Когда владелец проекта примет приглашение, подтвердите сопровождение.</p><a class="teacher-primary-link" href="/supervision">Руководитель проекта {icon('arrow')}</a></details>
            </main>
        </div>
        """
    )


@app.route("/teacher/projects", methods=["POST"])
@login_required
def create_teacher_project():
    return render_error_page('Нет доступа', 'Проекты создают ученики. Пригласите владельца кодом в разделе «Руководитель проекта».', 403)


@app.route('/project/<int:project_id>/transfer', methods=['POST'])
@login_required
def transfer_legacy_project(project_id):
    user = get_current_user()
    if user['role'] != 'teacher':
        return render_error_page('Нет доступа', 'Передача доступна только учителю-владельцу старого проекта.', 403)
    student_id = request.form.get('student_id', type=int)
    username = request.form.get('student_username', '').strip()
    if student_id is not None and not valid_database_id(student_id):
        return render_error_page('Некорректный ученик', 'Выберите ученика проекта.', 400)
    if len(username) > 30 or bool(student_id) == bool(username):
        return render_error_page('Выберите ученика', 'Выберите ученика из списка или укажите один логин, но не оба.', 400)
    conn = get_db()
    try:
        begin_project_write(conn, project_id)
        owned = conn.execute('SELECT id FROM projects WHERE id=? AND owner_id=?', (project_id, user['id'])).fetchone()
        if owned is None:
            return render_error_page('Нет доступа', 'Проект уже передан или принадлежит другому владельцу.', 403)
        if username:
            student = conn.execute("SELECT id FROM users WHERE username=? AND role='student'", (username,)).fetchone()
        else:
            student = conn.execute("SELECT u.id FROM users u JOIN project_members m ON m.user_id=u.id WHERE m.project_id=? AND u.id=? AND u.role='student'", (project_id, student_id)).fetchone()
        if student is None:
            return render_error_page('Ученик не найден', 'Выберите ученика проекта или существующий логин ученика.', 400)
        conn.executemany('INSERT INTO project_members(project_id,user_id) VALUES(?,?) ON CONFLICT(project_id,user_id) DO NOTHING', [(project_id, user['id']), (project_id, student['id'])])
        conn.execute('UPDATE projects SET owner_id=? WHERE id=?', (student['id'], project_id))
        conn.execute("UPDATE team_invitations SET state='cancelled',updated_at=CAST(CURRENT_TIMESTAMP AS TEXT) WHERE project_id=? AND state='pending'", (project_id,))
        conn.commit()
    finally:
        conn.close()
    flash('Проект передан ученику. Вы остались учителем проекта; задачи и результаты сохранены.')
    return redirect('/teacher')


@app.route(
    "/project/<int:project_id>/edit/<int:task_id>",
    methods=["POST"]
)
@login_required
def edit_project_task(project_id, task_id):

    if not is_project_owner(project_id):
        return (
            "Проект не найден или у вас нет доступа.",
            403
        )

    target = '/teacher' if request.form.get('next') == '/teacher' else board_return(project_id, request.form.get('return_to'))
    title = request.form.get('title', '').strip()
    deadline = request.form.get('deadline', '').strip()
    assignee_id = request.form.get('assignee_id', type=int)
    if assignee_id is not None and not valid_database_id(assignee_id):
        flash('Укажите корректного ответственного.', 'error')
        return redirect(target)
    if len(title) > 160 or not is_valid_date(deadline):
        flash('Название — до 160 символов; укажите корректную дату дедлайна.', 'error')
        return redirect(target)
    user = get_current_user()
    conn = get_db()
    try:
        begin_project_write(conn, project_id)
        owned = conn.execute('SELECT owner_id FROM projects WHERE id=?', (project_id,)).fetchone()
        if owned is None or owned['owner_id'] != user['id'] or user['role'] != 'student':
            return render_error_page('Нет доступа', 'Владелец проекта изменился.', 403)
        task = conn.execute('SELECT title,description,stage_number FROM tasks WHERE id=? AND project_id=?', (task_id,project_id)).fetchone()
        if task is None:
            flash('Задача не найдена.', 'error')
            return redirect(target)
        try:
            description, stage_number = task_fields(request.form, dict(task))
        except ValueError as exc:
            flash(str(exc), 'error')
            return redirect(target)
        if assignee_id is not None and not conn.execute(
                "SELECT 1 FROM project_members m JOIN users u ON u.id=m.user_id WHERE m.project_id=? AND u.id=? AND u.role='student'",
                (project_id,assignee_id)).fetchone():
            assignee_id = None
        conn.execute('UPDATE tasks SET title=?,deadline=?,assignee_id=?,description=?,stage_number=? WHERE id=? AND project_id=?',
                     (title or task['title'],deadline or None,assignee_id,description,stage_number,task_id,project_id))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    flash('Задача обновлена.', 'success')
    return redirect(target)


# =========================================================
# ERROR PAGES
# =========================================================

def render_error_page(title, message, status_code):

    return render_page(
        PAGE_STYLE
        + f"""
        <div class="login-page ui-error-page">
            {access_header('/')}
            <main class="login-box">
                <span class="eyebrow">Ошибка {status_code}</span>
                <h1>{escape(title)}</h1>
                <p>{escape(message)}</p>
                <a href="/" class="back">{icon('arrow-left')} Вернуться на главную</a>
            </main>
        </div>
        """,
    ), status_code


@app.errorhandler(404)
def page_not_found(error):

    return render_error_page(
        "Страница не найдена",
        "Проверьте адрес или вернитесь в своё рабочее пространство.",
        404
    )


@app.errorhandler(500)
def internal_server_error(error):

    app.logger.exception("Необработанная ошибка M-Flow: %s", error)

    return render_error_page(
        "Что-то пошло не так",
        "Мы уже зафиксировали ошибку. Обновите страницу или вернитесь на главную.",
        500
    )


@app.errorhandler(413)
def request_too_large(error):
    if request.is_json:
        return jsonify(success=False, error="Слишком большой запрос."), 413
    message = LIMIT_TEXT + ' Уменьшите размер вложений и повторите отправку.' if request.endpoint == 'project_stage_page' else (
        'Сократите текст или ссылку и повторите отправку.')
    return render_error_page('Слишком много данных', message, 413)


# =========================================================
# START
# =========================================================

# Optional new presentation; existing authenticated handlers keep every mutation.
from linear_view import register_linear_views
register_linear_views(app, login_required=login_required, current_user=get_current_user, get_db=get_db,
                      projects_for_user=get_projects, project_details=get_project_details,
                      tasks_for_project=get_tasks, members_for_project=get_project_members, token=csrf_token)

if __name__ == "__main__":

    app.run(
        debug=os.environ.get("M_FLOW_DEBUG") == "1"
    )
