"""Read-only student agenda across projects. Dates follow the school's business day."""
from collections import Counter
from datetime import timedelta
from html import escape
from urllib.parse import urlencode

from deadlines import deadline_info, parse_deadline
from interface import icon
from navigation import page_links, paginate_projects, task_url


PERIODS = {'all': 'Все сроки', 'overdue': 'Просрочено', 'week': 'На 7 дней',
           'later': 'Позже', 'undated': 'Без срока'}
DAYS = ('Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс')


def load_plan(conn, uid, today):
    rows = conn.execute("""SELECT t.id,t.title,t.project_id,t.stage_number,t.status,t.priority,
            t.assignee_id,t.deadline,p.name AS project_name
        FROM tasks t JOIN projects p ON p.id=t.project_id
        WHERE t.status!='done' AND (t.assignee_id=? OR t.assignee_id IS NULL)
        AND (p.owner_id=? OR EXISTS (SELECT 1 FROM project_members m
            WHERE m.project_id=p.id AND m.user_id=?))""", (uid, uid, uid)).fetchall()
    tasks = []
    for row in rows:
        due = deadline_info(row['deadline'], row['status'], today)
        days = due['days']
        period = ('undated' if days is None else 'overdue' if days < 0 else
                  'week' if days < 7 else 'later')
        tasks.append(dict(row, due=due, period=period))
    return sorted(tasks, key=lambda t: (t['due']['days'] is None, t['due']['days'] or 0, t['id']))


def task_row(task):
    due = task['due']
    date = due['label']
    if not due['date']:
        date = ''
    stage = task['stage_number']
    project = escape(task['project_name']) + (f' · Этап {stage}' if stage else '')
    state = 'В работе' if task['status'] == 'progress' else 'К выполнению'
    if task['assignee_id'] is None:
        state = 'Без исполнителя'
    urgent = '<em>Срочно</em>' if task['priority'] == 'urgent' else ''
    return f'''<li><a class="plan-row" href="{task_url(task)}">
        {icon('clock' if task['status'] == 'progress' else 'tasks')}
        <span><strong>{escape(task['title'])}</strong>{urgent}<small>{project}</small></span>
        <span class="plan-state">{state}</span>
        <span class="plan-date" data-due="{due['state']}">{date}</span>{icon('arrow')}</a></li>'''


def render_plan(tasks, args, today):
    query = args.get('q', '').strip()[:100]
    mine = args.get('mine') == '1'
    period = args.get('when', 'all')
    dates = [today + timedelta(days=n) for n in range(7)]
    if period not in PERIODS and parse_deadline(period) not in dates:
        period = 'all'
    params = {}
    if mine:
        params['mine'] = '1'
    if query:
        params['q'] = query
    matches = [t for t in tasks if (not mine or t['assignee_id'] is not None)
               and query.casefold() in (t['title'] + ' ' + t['project_name']).casefold()]
    counts = Counter(t['period'] for t in matches)
    counts.update(t['due']['date'] for t in matches)
    counts['all'] = len(matches)

    def period_link(key, label):
        url = escape(urlencode(dict(params, when=key)), quote=True)
        active = ' aria-current="page"' if key == period else ''
        return f'<a href="/plan?{url}"{active}>{label}<b data-count="{counts[key]}">{counts[key]}</b></a>'

    tabs = ''.join(period_link(key, title) for key, title in PERIODS.items())
    week = ''.join(period_link(day.isoformat(),
                   f'<span>{"Сегодня" if day == today else DAYS[day.weekday()]}</span><strong>{day:%d}<i>.{day:%m}</i></strong>')
                   for day in dates)
    visible = [t for t in matches if period in ('all', t['period'], t['due']['date'])]
    rows, page, pages = paginate_projects(visible, args.get('page', '1'))
    groups = []
    previous = None
    for task in rows:
        day = task['due']['display_date'] or task['due']['label']
        if day != previous:
            if previous is not None:
                groups.append('</ul>')
            groups.append(f'<h2>{day}</h2><ul>')
            previous = day
        groups.append(task_row(task))
    content = ''.join(groups) + '</ul>' if rows else ''
    if not tasks:
        content = f'<p class="plan-empty">Открытых задач нет. <a href="/#my-projects">Мои проекты {icon("arrow")}</a></p>'
    elif not rows:
        content = '<p class="plan-empty">По этим условиям задач нет. <a href="/plan">Показать все</a></p>'
    pages_nav = page_links('/plan', page, page < pages, dict(params, when=period), '#plan-list', page_total=pages)
    reset = '<a href="/plan">Сбросить</a>' if params or period != 'all' else ''
    return f'''<main class="personal-plan">
      <header><h1>Мой план</h1><a href="/#my-projects">Мои проекты {icon('arrow')}</a></header>
      <form method="get" action="/plan"><input type="hidden" name="when" value="{period}">
        <label>{icon('search')}<input type="search" name="q" maxlength="100" aria-label="Задача или проект"
          placeholder="Задача или проект" value="{escape(query, quote=True)}"></label>
        <label><input type="checkbox" name="mine" value="1" {'checked' if mine else ''}>Только мои</label>
        <button type="submit">Найти</button>{reset}</form>
      <nav class="plan-periods" aria-label="Сроки">{tabs}</nav>
      <nav class="plan-days" aria-label="Дни недели">{week}</nav>
      <div id="plan-list" tabindex="-1">{content}{pages_nav}</div></main>'''
