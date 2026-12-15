"""Small rendering and validation helpers for the project task board."""
from hashlib import sha256
from html import escape
from urllib.parse import urlencode, urlsplit

from database import begin_project_write, execute_schema, table_columns, form_database_id, insert_id
from deadlines import DEADLINE_FILTERS, TASK_SORTS, parse_deadline
from project_stages import STAGES

PRIORITIES = {'low':'Низкий', 'normal':'Обычный', 'high':'Высокий', 'urgent':'Срочный'}



class TaskConflict(Exception):
    """The row changed after the student saw the board or the plan."""


def move_task(conn, user, project_id, task_id, target, *, expected=None, personal=False):
    """Authorize and write under the same lock as edits to assignments and membership."""
    states = ('todo', 'progress', 'done')
    if target not in states or (expected is not None and expected not in states):
        raise ValueError('Выберите статус задачи.')
    if user['role'] != 'student':
        raise PermissionError('Статус меняет ученик.')
    begin_project_write(conn, project_id)
    try:
        # Project owners can manage the full board. The personal plan is scoped
        # more narrowly to assigned and owner-managed unassigned tasks.
        task = conn.execute("""SELECT t.id,t.status,t.title,t.assignee_id,p.owner_id,
                   t.deadline,t.priority,t.stage_number,u.username AS assignee_name
            FROM tasks t JOIN projects p ON p.id=t.project_id LEFT JOIN users u ON u.id=t.assignee_id
            WHERE t.id=? AND p.id=? AND (p.owner_id=? OR
                (t.assignee_id=? AND EXISTS (SELECT 1 FROM project_members m
                 WHERE m.project_id=p.id AND m.user_id=?)))""",
            (task_id, project_id, user['id'], user['id'], user['id'])).fetchone()
        if not task or (personal and task['assignee_id'] not in (None, user['id'])):
            raise PermissionError('Задача больше не доступна для изменения.')
        if expected is not None and expected != task['status']:
            raise TaskConflict('Статус уже изменился. Откройте актуальную задачу.')
        result = conn.execute('''UPDATE tasks SET status=?,done=?
            WHERE id=? AND project_id=? AND status=?''',
            (target, int(target == 'done'), task_id, project_id, task['status']))
        if result.rowcount != 1:
            raise TaskConflict('Задача изменилась. Обновите список.')
        conn.commit()
        return dict(task)
    except Exception:
        conn.rollback()
        raise


def details_version(task, *, with_priority):
    # Status and reports are independent of these fields and are never overwritten here.
    keys = ('id', 'title', 'deadline', 'assignee_id', 'description', 'stage_number')
    if with_priority:
        keys += ('priority',)
    return sha256(repr([task[k] for k in keys]).encode('utf-8')).hexdigest()


def lock_owner(conn, pid, user):
    begin_project_write(conn, pid)
    owned = conn.execute('SELECT owner_id FROM projects WHERE id=?', (pid,)).fetchone()
    if not owned or user['role'] != 'student' or owned['owner_id'] != user['id']:
        raise PermissionError('Владелец проекта изменился. Обновите страницу.')


def save_details(conn, user, pid, tid, form, *, studio=False):
    """Use one transactional validation path for both task surfaces."""
    try:
        lock_owner(conn, pid, user)
        previous = {}
        if tid is not None:
            task = conn.execute('SELECT * FROM tasks WHERE id=? AND project_id=?', (tid, pid)).fetchone()
            if task is None:
                raise TaskConflict('Задача больше недоступна.')
            previous = dict(task)
            version = form.get('task_version')
            if (studio or version is not None) and version != details_version(previous, with_priority=studio):
                raise TaskConflict('Задачу уже изменили. Скопируйте нужный текст и откройте её заново.')
        title = form.get('title', '').strip()
        if not title and not studio:
            title = previous.get('title', '')
        deadline = form.get('deadline', '').strip()
        if not title or len(title) > 160 or (deadline and not parse_deadline(deadline)):
            raise ValueError('Укажите название до 160 символов и проверьте дату.')
        description, number = task_fields(form, previous)
        priority = previous.get('priority', 'normal')
        if tid is None or studio:
            priority = form.get('priority', priority)
            if priority not in PRIORITIES:
                raise ValueError('Выберите приоритет задачи.')
        raw = form.get('assignee_id')
        assignee = form_database_id(raw) if raw else None
        if assignee and not conn.execute("""SELECT 1 FROM project_members m
                JOIN users u ON u.id=m.user_id WHERE m.project_id=? AND u.id=? AND u.role='student'""",
                (pid, assignee)).fetchone():
            raise ValueError('Исполнитель больше не в команде. Выберите другого участника.')
        values = (title, deadline or None, priority, assignee, description, number)
        if tid is None:
            tid = insert_id(conn, """INSERT INTO tasks(project_id,title,deadline,priority,assignee_id,
                description,stage_number,done,status) VALUES(?,?,?,?,?,?,?,0,'todo')""", (pid, *values))
        else:
            conn.execute("""UPDATE tasks SET title=?,deadline=?,priority=?,assignee_id=?,description=?,
                stage_number=? WHERE id=? AND project_id=?""", (*values, tid, pid))
        row = conn.execute("""SELECT t.id,t.title,t.priority,t.status,t.assignee_id,t.stage_number,t.deadline,
            u.username AS assignee_name FROM tasks t LEFT JOIN users u ON u.id=t.assignee_id
            WHERE t.id=? AND t.project_id=?""", (tid, pid)).fetchone() if studio else None
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


def change_priority(conn, user, pid, tid, priority, expected=None):
    if (not isinstance(priority, str) or priority not in PRIORITIES or
            (expected is not None and (not isinstance(expected, str) or expected not in PRIORITIES))):
        raise ValueError('Выберите приоритет задачи.')
    try:
        lock_owner(conn, pid, user)
        row = conn.execute('SELECT priority FROM tasks WHERE id=? AND project_id=?', (tid, pid)).fetchone()
        if not row:
            raise ValueError('Задача не найдена.')
        if expected is not None and row['priority'] != expected:
            raise TaskConflict('Приоритет уже изменён. Обновите список.')
        conn.execute('UPDATE tasks SET priority=? WHERE id=? AND project_id=?', (priority, tid, pid))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def initialize_task_board(conn):
    columns = table_columns(conn, 'tasks')
    if 'description' not in columns:
        execute_schema(conn, "ALTER TABLE tasks ADD COLUMN description TEXT NOT NULL DEFAULT ''")
    if 'stage_number' not in columns:
        execute_schema(conn, 'ALTER TABLE tasks ADD COLUMN stage_number INTEGER CHECK(stage_number BETWEEN 1 AND 5)')


def task_fields(form, previous=None):
    previous = previous or {}
    description = form.get('description', previous.get('description', '')).strip()
    if len(description) > 3000:
        raise ValueError('Описание задачи — до 3000 символов.')
    raw = form.get('stage_number', previous.get('stage_number'))
    if raw in (None, ''):
        number = None
    elif str(raw) in ('1','2','3','4','5'):
        number = int(raw)
    else:
        raise ValueError('Выберите один из пяти этапов или «Без этапа».')
    return description, number


def board_return(project_id, value, default=None):
    base = f'/project/{project_id}'
    if not isinstance(value, str) or len(value) > 2000 or '\\' in value or any(ord(c) < 32 for c in value):
        return default or base + '#task-board'
    try:
        parsed = urlsplit(value)
    except ValueError:
        return default or base + '#task-board'
    if parsed.scheme or parsed.netloc or parsed.path != base:
        return default or base + '#task-board'
    return value


def options(values, current):
    return ''.join(f'<option value="{escape(str(key),quote=True)}" {"selected" if str(current or "") == str(key) else ""}>{escape(label)}</option>' for key,label in values.items())


def stage_options(current):
    return options({'':'Без этапа', **{str(n): f'Этап {n} · {title}' for n,title in STAGES}}, current)


def task_edit_fields(task, members):
    return f'''<label>Название задачи<input name="title" required maxlength="160" value="{escape(task['title'],quote=True)}"></label>
        <label>Описание задачи<textarea name="description" maxlength="3000" rows="5">{escape(task['description'])}</textarea></label>
        <label>Дедлайн задачи<input name="deadline" type="date" value="{escape(task['deadline'] or '',quote=True)}"></label>
        <label>Ответственный за задачу<select name="assignee_id">{options({'':'Не назначать', **{str(m['id']):m['username'] for m in members if m['role']=='student'}}, task['assignee_id'])}</select></label>
        <label>Этап проекта<select name="stage_number">{stage_options(task['stage_number'])}</select></label>
        <p class="t-muted">Связь с этапом помогает организовать работу. Выполнение задачи не означает принятие этапа учителем.</p>'''


def create_form(pid, members, token, return_to, values=None, error=''):
    task = dict(title='',description='',deadline='',assignee_id=None,stage_number=None)
    task.update(values or {})
    priority = task.get('priority','normal')
    return f'''<details class="board-disclosure task-create" id="task-create"><summary data-ui-icon="plus">Добавить задачу</summary>
        <div class="task-detail-content"><h2>Добавить задачу</h2><p>Опишите конкретный результат, назначьте ответственного и срок.</p>
        {f'<p role="alert">{escape(error)}</p>' if error else ''}
        <form action="/project/{pid}/add" method="post" class="add-task-form board-task-form">
        {token}<input type="hidden" name="return_to" value="{escape(return_to,quote=True)}">
        {task_edit_fields(task, members)}
        <label>Приоритет новой задачи<select name="priority">{options(PRIORITIES,priority)}</select></label>
        <button type="submit" data-ui-icon="plus">Добавить</button></form></div></details>'''


def render_filters(pid, user, members, state):
    base = f'/project/{pid}'
    def link(**updates):
        args = dict(state)
        args.update(updates)
        return escape(base + '?' + urlencode({k:v for k,v in args.items() if v not in ('',None)}) + '#task-board',quote=True)
    quick = [('Все',dict(mine='',due=''))]
    if user['role'] == 'student':
        quick.append(('Мои',dict(mine='1',due='')))
    quick += [('Скоро срок',dict(mine='',due='week')), ('Просрочены',dict(mine='',due='overdue'))]
    quick_html = ''.join(f'<a href="{link(**args)}" {"aria-current=\"true\"" if all(str(state.get(k) or "") == v for k,v in args.items()) else ""}>{label}</a>' for label,args in quick)
    chips = []
    labels = {'q':'Поиск', 'priority':'Приоритет', 'due':'Срок', 'mine':'Мои задачи', 'assignee':'Исполнитель', 'stage':'Этап'}
    people = {str(m['id']):m['username'] for m in members if m['role']=='student'}
    values = {'priority':PRIORITIES, 'due':DEADLINE_FILTERS, 'assignee':{'none':'Не назначен',**people},
              'stage':{'none':'Без этапа',**{str(n):str(n) for n in range(1,6)}}}
    for key,label in labels.items():
        if state.get(key):
            value = values.get(key,{}).get(state[key], state[key]) if key != 'mine' else ''
            chips.append(f'<span>{label}{": " + escape(value) if value else ""}</span>')
    advanced = any(state.get(k) for k in ('priority','assignee','stage')) or state['sort'] != 'priority'
    return f'''<form method="get" class="task-filters board-filters" action="{base}#task-board">
        <div class="board-search"><input type="search" name="q" value="{escape(state['q'],quote=True)}" placeholder="Найти задачу…" aria-label="Поиск по названию задачи"><button type="submit" data-ui-icon="search">Найти</button></div>
        {f'<input type="hidden" name="mine" value="{state["mine"]}">' if user['role']=='student' else ''}<input type="hidden" name="column" value="{state['column']}"><input type="hidden" name="view_stage" value="{escape(state.get('view_stage', ''), quote=True)}">
        <details class="board-advanced" {"open" if advanced else ""}><summary data-ui-icon="filter">Фильтры</summary><div>
        <label>Приоритет<select name="priority" aria-label="Фильтр приоритета">{options({'':'Любой приоритет',**PRIORITIES},state['priority'])}</select></label>
        <label>Срок<select name="due" aria-label="Фильтр срока">{options(DEADLINE_FILTERS,state['due'])}</select></label>
        <label>Исполнитель<select name="assignee" aria-label="Фильтр исполнителя">{options({'':'Все исполнители','none':'Не назначен',**people},state['assignee'])}</select></label>
        <label>Этап<select name="stage" aria-label="Фильтр этапа">{options({'':'Все этапы','none':'Без этапа',**{str(n):f'Этап {n}' for n in range(1,6)}},state['stage'])}</select></label>
        <label>Порядок<select name="sort" aria-label="Сортировка задач">{options(TASK_SORTS,state['sort'])}</select></label><button data-ui-icon="filter">Применить</button></div></details>
        </form><nav class="board-quick" aria-label="Быстрые фильтры задач">{quick_html}</nav>
        <div class="board-active">{''.join(chips)}{f'<a class="filter-reset" href="{base}#task-board">Сбросить</a>' if chips or state['sort'] != 'priority' else ''}</div>'''
