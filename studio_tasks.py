"""Compact task data for the editor. Task details stay on the existing board."""
from collections import defaultdict

from flask import render_template

from deadlines import deadline_info, deadline_text, task_sort_key, format_timestamp
from design_suite import initials
from interface import icon
from task_board import PRIORITIES, details_version

INLINE_LIMIT = 36
STATUSES = {'todo': 'К выполнению', 'progress': 'В работе', 'done': 'Готово'}
# Membership is checked again when reading the rows, including late loads.
PROJECT_ACCESS = """EXISTS (SELECT 1 FROM projects p WHERE p.id=t.project_id
    AND (p.owner_id=? OR EXISTS (SELECT 1 FROM project_members m
         WHERE m.project_id=p.id AND m.user_id=?)))"""
TASKS = f"""SELECT t.id,t.title,t.priority,t.status,t.assignee_id,t.stage_number,t.deadline,
                   u.username AS assignee_name
              FROM tasks t LEFT JOIN users u ON u.id=t.assignee_id
              WHERE t.project_id=? AND {PROJECT_ACCESS} ORDER BY t.id"""


def card(row, uid, can_manage, today):
    info = deadline_info(row['deadline'], row['status'], today)
    return dict(id=str(row['id']), title=row['title'], stage=row['stage_number'] or 0,
                status=row['status'], priority=row['priority'],
                assignee=str(row['assignee_id'] or 0), name=row['assignee_name'] or 'Без исполнителя',
                initials=initials(row['assignee_name']) if row['assignee_name'] else '',
                mine=row['assignee_id'] == uid, editable=can_manage or row['assignee_id'] == uid,
                days=info['days'], due=info['state'], deadline=deadline_text(info),
                when=info['label'] if info['state'] in ('today', 'tomorrow') else info['display_date'] or info['label'])


def cards(rows, user, project, today):
    student = user['role'] == 'student'
    uid = user['id'] if student else -1
    return [card(r, uid, project['owner_id'] == uid, today) for r in rows]


def index(conn, user, project, today):
    rows = conn.execute(TASKS, (project['id'], user['id'], user['id']))
    return cards(rows, user, project, today)


def detail(conn, pid, tid, user, today):
    uid = user['id']
    task = conn.execute(f"""SELECT t.*,p.owner_id,u.username AS assignee_name
        FROM tasks t JOIN projects p ON t.project_id=p.id LEFT JOIN users u ON u.id=t.assignee_id
        WHERE t.id=? AND t.project_id=? AND {PROJECT_ACCESS}""", (tid,pid,uid,uid)).fetchone()
    if not task:
        return None
    owner = user['role'] == 'student' and task['owner_id'] == uid
    updates = conn.execute(f"""SELECT r.body,r.created_at,u.username FROM task_updates r
        JOIN users u ON u.id=r.user_id JOIN tasks t ON t.id=r.task_id
        WHERE t.id=? AND t.project_id=? AND {PROJECT_ACCESS} ORDER BY r.id DESC LIMIT 4""",
        (tid,pid,uid,uid)).fetchall()
    return dict(task=card(task, uid if user['role'] == 'student' else -1, owner, today),
                description=task['description'], deadline=task['deadline'] or '',
                version=details_version(task, with_priority=True) if owner else '',
                updates=[dict(author=r['username'], body=r['body'], when=format_timestamp(r['created_at']))
                         for r in updates[:3]], more=len(updates)>3)


def editor_tasks(conn, project, user):
    """Bound initial HTML and DB results even when a class has hundreds of tasks."""
    pid, uid = project['id'], user['id']
    rows = conn.execute(TASKS + ' LIMIT ?', (pid, uid, uid, INLINE_LIMIT + 1)).fetchall()
    deferred = len(rows) > INLINE_LIMIT
    mine = defaultdict(list)
    counts = {}
    if user['role'] == 'student':
        if deferred:
            # At most four deadline links per stage are displayed in the inspector.
            earliest = conn.execute(f"""WITH ranked AS (
                SELECT t.id,t.title,t.stage_number,t.status,t.deadline,
                    COUNT(*) OVER (PARTITION BY t.stage_number) AS total,
                    ROW_NUMBER() OVER (PARTITION BY t.stage_number ORDER BY
                        CASE WHEN t.deadline IS NULL OR t.deadline='' THEN 1 ELSE 0 END,
                        t.deadline,t.id) AS position
                FROM tasks t WHERE t.project_id=? AND t.assignee_id=? AND t.status<>'done'
                    AND t.stage_number IS NOT NULL AND {PROJECT_ACCESS})
                SELECT * FROM ranked WHERE position<=4 ORDER BY stage_number,position""",
                (pid,uid,uid,uid))
            for row in earliest:
                counts[row['stage_number']] = row['total']
                mine[row['stage_number']].append(row)
        else:
            for row in rows:
                if row['assignee_id'] == uid and row['stage_number'] and row['status'] != 'done':
                    mine[row['stage_number']].append(row)
            for number, group in mine.items():
                counts[number] = len(group)
                group.sort(key=lambda t: task_sort_key(t, 'deadline'))
    return dict(inline=None if deferred else rows, mine=mine, counts=counts)


def task_panel(project, tasks, user, selected, members, names, token, today):
    pid = project['id']
    owner = user['role'] == 'student' and project['owner_id'] == user['id']
    inline = tasks['inline']
    items = None if inline is None else cards(inline, user, project, today)
    filters = [('all', 'Все'), ('open', 'Открытые')]
    if user['role'] == 'student':
        filters.append(('mine', 'Мои'))
    filters += [('overdue', 'Просрочены'), ('done', 'Готово')]
    return render_template('studio_tasks.html', pid=pid, stage=selected+1, items=items, owner=owner,
        members=[m for m in members if m['role']=='student'], names=names, token=token,
        filters=filters, statuses=STATUSES, priorities=PRIORITIES, icon=icon)
