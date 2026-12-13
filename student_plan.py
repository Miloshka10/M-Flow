"""Personal agenda. Only the chosen page needs task bodies and formatted dates."""
from collections import Counter, defaultdict
from datetime import timedelta
from html import escape
from urllib.parse import urlencode

from deadlines import deadline_info, parse_deadline
from interface import icon
from navigation import bounded_page, page_links, task_url

PERIODS = {'all': 'Все сроки', 'overdue': 'Просрочено', 'week': 'На 7 дней',
           'later': 'Позже', 'undated': 'Без срока'}
DAYS = ('Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс')
MODES = {'all': 'Все задачи', 'todo': 'К выполнению', 'progress': 'В работе',
         'important': 'Важные и срочные', 'team': 'Без исполнителя'}
PAGE_SIZE = 12
SCOPE = """FROM tasks t JOIN projects p ON p.id=t.project_id
    WHERE t.status!='done' AND (t.assignee_id=? OR t.assignee_id IS NULL)
    AND (p.owner_id=? OR EXISTS (SELECT 1 FROM project_members m
        WHERE m.project_id=p.id AND m.user_id=?))"""


class HomeSchedule:
    """Keep exact counts, but at most six links for each part of the home calendar."""
    limit = 6

    def __init__(self):
        self.rows = defaultdict(list)
        self.counts = Counter()

    def load(self, conn, projects, uid, today):
        by_id = {p['id']: p for p in projects}
        dates = {}
        # ISO dates sort in day order. Ignore malformed legacy text for the
        # calendar, while keeping those tasks reachable under «Без срока».
        rows = conn.execute("""SELECT t.id,t.project_id,t.title,t.status,t.deadline,t.assignee_id,
                   t.stage_number,t.priority
            FROM tasks t JOIN projects p ON p.id=t.project_id
            WHERE t.status!='done' AND (p.owner_id=? OR EXISTS
                (SELECT 1 FROM project_members m WHERE m.project_id=p.id AND m.user_id=?))
            ORDER BY t.deadline,t.id""", (uid, uid))
        for row in rows:
            project = by_id.get(row['project_id'])
            if project is None:
                continue
            value = row['deadline']
            if value not in dates:
                dates[value] = deadline_info(value, today=today)
            info = dates[value]
            project['overdue'] += info['state'] == 'overdue'
            if row['assignee_id'] not in (None, uid):
                continue
            project['plan_size'] = project.get('plan_size', 0) + 1
            if not info['active']:
                self.counts['undated'] += 1
                continue
            days = info['days']
            key = min(7, max(-1, days))
            self.counts[key] += 1
            if len(self.rows[key]) < self.limit:
                self.rows[key].append((project, dict(row, deadline_info=info)))
            if row['assignee_id'] == uid and days < 7:
                # Today's deadline first, then overdue tasks, then the rest of the week.
                rank = (0 if days == 0 else 1 if days < 0 else 2, days, row['id'])
                if rank < project.get('next_due', (3,)):
                    project['next_due'] = rank


def filters(args, today):
    """Only carry known parameters across filters, pagination and POST redirects."""
    params = {}
    if args.get('mine') == '1':
        params['mine'] = '1'
    if query := args.get('q', '').strip()[:100]:
        params['q'] = query
    mode = args.get('mode', 'all')
    if mode in MODES and mode != 'all' and not (mode == 'team' and params.get('mine')):
        params['mode'] = mode
    raw = args.get('project', '')
    if raw.isascii() and raw.isdigit() and 0 < len(raw) <= 19 and 0 < int(raw) <= 2**63 - 1:
        params['project'] = int(raw)
    period = args.get('when', 'all')
    day = parse_deadline(period)
    # This is a rolling week, anchored to the school's calendar, not UTC.
    if day and abs((day - today).days) < 3660:
        params['when'] = day.isoformat()
        start = parse_deadline(args.get('start', ''))
        if start and 0 <= (day - start).days < 7:
            params['start'] = start.isoformat()
    elif period in PERIODS and period != 'all':
        params['when'] = period
    elif period == 'range':
        start = parse_deadline(args.get('start', ''))
        if start and abs((start - today).days) < 3660:
            params.update(when='range', start=start.isoformat())
    page = bounded_page(args.get('page', '1'))
    if page > 1:
        params['page'] = page
    return params


def plan_url(params):
    return '/plan' + ('?' + urlencode(params) if params else '')


def week_start(params, today):
    if params.get('start'):
        return parse_deadline(params['start'])
    selected = parse_deadline(params.get('when'))
    return today if not selected else today + timedelta(days=((selected - today).days // 7) * 7)


def load_plan(conn, uid, today, params):
    # The database contains legacy malformed dates, and SQLite cannot casefold
    # Cyrillic. Stream the index once and retain only ids in calendar buckets.
    query = params.get('q', '').casefold()
    mode = params.get('mode', 'all')
    selected = params.get('when', 'all')
    start = week_start(params, today)
    columns = 't.id,t.project_id,p.name,t.priority,t.status,t.assignee_id,t.deadline'
    if query:
        columns += ',t.title'
    scope = (uid, uid, uid)
    rows = conn.execute(f'SELECT {columns} {SCOPE} ORDER BY t.id', scope)
    projects, dates = {}, {}
    buckets = defaultdict(list)
    counts = Counter()
    for row in rows:
        pid = row['project_id']
        projects[pid] = row['name']
        if params.get('project') and pid != params['project']:
            continue
        if params.get('mine') and row['assignee_id'] is None:
            continue
        if mode in ('todo', 'progress') and mode != row['status']:
            continue
        if mode == 'team' and row['assignee_id'] is not None:
            continue
        if mode == 'important' and row['priority'] not in ('urgent', 'high'):
            continue
        if query and query not in (row['title'] + ' ' + row['name']).casefold():
            continue
        value = row['deadline']
        if value not in dates:
            day = parse_deadline(value)
            days = (day - today).days if day else None
            period = ('undated' if day is None else 'overdue' if days < 0 else
                      'week' if days < 7 else 'later')
            dates[value] = (day, period)
        day, period = dates[value]
        counts['all'] += 1
        counts[period] += 1
        if day:
            counts[value] += 1
        if (selected in ('all', period) or (day and selected == value)
                or (selected == 'range' and day and 0 <= (day - start).days < 7)):
            buckets[day].append(row['id'])
    total = sum(map(len, buckets.values()))
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(params.get('page', 1), pages)
    skip = (page - 1) * PAGE_SIZE
    ids = []
    for day in sorted(buckets, key=lambda d: (d is None, d)):
        group = buckets[day]
        if skip >= len(group):
            skip -= len(group)
            continue
        ids.extend(group[skip:skip + PAGE_SIZE - len(ids)])
        if len(ids) == PAGE_SIZE:
            break
        skip = 0
    tasks = []
    if ids:
        placeholders = ','.join('?' for _ in ids)
        details = conn.execute(f"""SELECT t.id,t.title,t.project_id,t.stage_number,t.status,t.priority,
            t.assignee_id,t.deadline,p.name AS project_name,p.owner_id
            {SCOPE} AND t.id IN ({placeholders})""", (*scope, *ids))
        fetched = {row['id']: row for row in details}
        for tid in ids:
            row = fetched.get(tid)
            if row:
                tasks.append(dict(row, due=deadline_info(row['deadline'], row['status'], today),
                                  editable=uid in (row['owner_id'], row['assignee_id'])))
    return dict(rows=tasks, page=page, pages=pages, projects=projects, counts=counts, total=total)


def task_row(task, params, token):
    stage = task['stage_number']
    project = escape(task['project_name']) + (f' · Этап {stage}' if stage else '')
    state = 'В работе' if task['status'] == 'progress' else 'К выполнению'
    if task['assignee_id'] is None:
        state += ' · Без исполнителя'
    urgent = {'urgent': 'Срочно', 'high': 'Важная'}.get(task['priority'])
    priority = f'<em>{urgent}</em>' if urgent else ''
    action = ''
    if task['editable']:
        start = task['status'] != 'progress'
        target, label, symbol = ('progress', 'Начать', 'arrow') if start else ('done', 'Готово', 'check')
        action = f'''<form method="post" class="plan-update" action="{escape(plan_url(params))}#plan-list">
            <input type="hidden" name="csrf_token" value="{escape(token)}">
            <input type="hidden" name="project_id" value="{task['project_id']}">
            <input type="hidden" name="task_id" value="{task['id']}">
            <input type="hidden" name="expected" value="{task['status']}">
            <button type="submit" class="secondary" name="status" value="{target}"
                aria-label="{label} · {escape(task['title'])}">{icon(symbol)}{label}</button></form>'''
    return f'''<li data-plan-task="{task['id']}" data-state="{task['status']}">
        <a class="plan-row" href="{task_url(task)}"><span class="plan-mark">{icon('clock' if task['status'] == 'progress' else 'tasks')}</span>
        <span class="plan-label"><strong>{escape(task['title'])}</strong>{priority}
        <small>{project}</small></span><span class="plan-state">{state}</span>
        </a>{action}</li>'''


def render_week(params, counts, today):
    start = week_start(params, today)
    days = [start + timedelta(days=n) for n in range(7)]
    link_params = {k: v for k, v in params.items() if k not in ('when', 'start', 'page')}
    def go(offset):
        date = start + timedelta(days=offset)
        dest = dict(link_params, when='week') if date == today else dict(link_params, when='range', start=date.isoformat())
        name = 'Предыдущая неделя' if offset < 0 else 'Следующая неделя'
        return f'<a href="{escape(plan_url(dest))}" aria-label="{name}" title="{name}">{icon("arrow-left" if offset < 0 else "arrow")}</a>'
    peak = max(1, max(counts[d.isoformat()] for d in days))
    items = []
    for day in days:
        date = day.isoformat()
        count = counts[date]
        dest = dict(link_params, when=date)
        if start != today:
            dest['start'] = start.isoformat()
        url = plan_url(dest)
        active = ' aria-current="date"' if params.get('when') == date else ''
        label = 'Сегодня' if day == today else DAYS[day.weekday()]
        items.append(f'''<a href="{escape(url)}"{active} data-today="{int(day == today)}"
            aria-label="{label}, {day:%d.%m.%Y} · задач {count}">
            <span>{label}</span><strong>{day:%d}<i>.{day:%m}</i></strong>
            <span class="plan-scale" aria-hidden="true"><i style="width:{round(count*100/peak)}%"></i></span>
            <b data-count="{count}">{count}</b></a>''')
    reset = (f'<a href="{escape(plan_url(dict(link_params, when="week")))}">Текущая неделя</a>'
             if start != today else '')
    return f'''<aside class="plan-week" aria-label="Календарь задач">
        <header>{go(-7)}<h2>{start:%d.%m} — {days[-1]:%d.%m}</h2>{go(7)}</header>
        <nav class="plan-days" aria-label="Дни недели">{"".join(items)}</nav>{reset}</aside>'''


def plan_notice(notice, token, params):
    if not notice:
        return ''
    undo = ''
    if notice.get('task_id'):
        undo = f'''<form method="post" action="{escape(plan_url(params))}#plan-list">
            <input type="hidden" name="csrf_token" value="{escape(token)}">
            <input type="hidden" name="task_id" value="{notice['task_id']}">
            <input type="hidden" name="project_id" value="{notice['project_id']}">
            <input type="hidden" name="expected" value="{notice['status']}">
            <button class="secondary" name="status" value="{notice['before']}">{icon("return")} Отменить</button>
            </form>'''
    return f'<div class="plan-notice" role="status"><span>{escape(notice["text"])}</span>{undo}</div>'


def render_plan(plan, params, today, token, notice=None):
    query = params.get('q', '')
    mine = params.get('mine')
    period = params.get('when', 'all')
    project = params.get('project')
    mode = params.get('mode', 'all')
    base = {k: v for k, v in params.items() if k not in ('when', 'page', 'start')}
    counts = plan['counts']
    def period_link(key, label):
        url = escape(plan_url(dict(base, when=key)))
        active = ' aria-current="page"' if key == period else ''
        return f'<a href="{url}"{active}>{label}<b data-count="{counts[key]}">{counts[key]}</b></a>'

    tabs = ''.join(period_link(key, title) for key, title in PERIODS.items())
    tasks = plan['rows']
    groups = []
    previous = None
    for task in tasks:
        due = task['due']
        day = due['display_date'] or due['label']
        if day != previous:
            if previous is not None:
                groups.append('</ul>')
            label = due['label'] if due['date'] else ''
            groups.append(f'<h2 data-due="{due["state"]}">{escape(day)}<small>{escape(label)}</small></h2><ul>')
            previous = day
        groups.append(task_row(task, params, token))
    content = ''.join(groups) + '</ul>' if tasks else ''
    if not plan['projects']:
        content = f'<p class="plan-empty">Открытых задач нет. <a href="/#my-projects">Мои проекты {icon("arrow")}</a></p>'
    elif not tasks:
        content = '<p class="plan-empty">По этим условиям задач нет. <a href="/plan">Показать все</a></p>'
    links = {k: v for k, v in params.items() if k != 'page'}
    pages_nav = page_links('/plan', plan['page'], plan['page'] < plan['pages'], links, '#plan-list', page_total=plan['pages'])
    reset = '<a href="/plan">Сбросить</a>' if links else ''
    projects = sorted(plan['projects'].items(), key=lambda item: (item[1].casefold(), item[0]))
    def options(items, selected):
        return ''.join(f'<option value="{key}" {"selected" if key == selected else ""}>{escape(title)}</option>'
                       for key, title in items)
    if project and project not in plan['projects']:
        projects.insert(0, (project, 'Нет открытых задач'))
    dates = ''.join(f'<input type="hidden" name="{key}" value="{value}">' for key, value in links.items()
                    if key in ('when', 'start'))
    header = f'<header><h1>Мой план</h1><a href="/#my-projects">Мои проекты {icon("arrow")}</a></header>'
    if not plan['projects'] and not links:
        return f'''<main class="personal-plan">{header}<section id="plan-list">
            {plan_notice(notice, token, params)}<div class="plan-start">{icon("calendar")}
            <h2>Открытых задач нет</h2><p>Здесь появятся твои задачи и задачи команды без исполнителя.</p>
            <a href="/#my-projects" class="btn">Открыть проекты {icon("arrow")}</a></div></section></main>'''
    return f'''<main class="personal-plan">{header}
      <form class="plan-search" method="get" action="/plan">{dates}
        <label>{icon('search')}<input type="search" name="q" maxlength="100" aria-label="Задача или проект"
          placeholder="Задача или проект" value="{escape(query)}"></label>
        <label><input type="checkbox" name="mine" value="1" {'checked' if mine else ''}>Только мои</label>
        <details class="plan-filters" {'open' if project or mode != 'all' else ''}>
          <summary>{icon('filter')} Фильтры</summary>
          <div><select name="project" aria-label="Проект"><option value="">Все проекты</option>{options(projects, project)}</select>
          <select name="mode" aria-label="Какие задачи показать">{options(MODES.items(), mode)}</select></div>
        </details><button type="submit">Найти</button>{reset}</form>
      <nav class="plan-periods" aria-label="Сроки">{tabs}</nav>
      <div class="plan-layout">{render_week(params, counts, today)}
        <section id="plan-list" tabindex="-1" aria-label="Задачи">
        {plan_notice(notice, token, params)}{content}{pages_nav}</section></div></main>'''
