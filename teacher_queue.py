"""A bounded view of the existing teacher overview, not a new workflow/state store."""
from interface import icon
from navigation import center_url
from datetime import datetime, timezone
from html import escape
from urllib.parse import urlencode

from deadlines import MOSCOW

WORK_KINDS = {'all': 'Все работы', 'repeat': 'Повторные сдачи', 'stage': 'Этапы', 'defense': 'Видеозащиты', 'report': 'Отчёты — информация'}
WORK_SORTS = {'oldest': 'Сначала ранние', 'newest': 'Сначала новые'}
PAGE_SIZE = 20


def sent_date(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
        return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def entries(project):
    pid = project['id']
    names = [s['name'] for s in project['students']]
    team = ', '.join(names[:3]) + (f' и ещё {len(names)-3}' if len(names) > 3 else '')
    common = dict(project_id=pid, project_name=project['name'], team=team)
    stage = project['current_stage']
    if stage and stage['state'] == 'review':
        yield dict(common, key=f'stage-{pid}-{stage["number"]}', kind='stage',
                   title=f'Этап {stage["number"]}: {stage["title"]}', author=stage.get('author_name'),
                   sent=stage.get('updated_at'), revision=stage['revision'], requires_decision=True,
                   href=f'/project/{pid}/stages#stage-{stage["number"]}', action='Проверить этап', body='',
                   previous_decision=bool(stage.get('reviewed_by')),
                   history_href=f'/project/{pid}/history?work=stage-{stage["number"]}')
    defense = project['defense']
    if defense.get('revision') and defense['state'] == 'submitted':
        yield dict(common, key=f'defense-{pid}', kind='defense', title='Видеозащита',
                   author=defense.get('author_name'), sent=defense.get('updated_at'), revision=defense['revision'],
                   requires_decision=True, href=f'/project/{pid}/defense',
                   previous_decision=bool(defense.get('reviewer_id')), history_href=f'/project/{pid}/history?work=defense',
                   action='Проверить видеозащиту', body='')
    for entry in project['reports']:
        report = entry['report']
        yield dict(common, key=f'report-{pid}-{report["id"]}', kind='report',
                   title='Отчёт: ' + entry['task_title'], author=report['username'], sent=report['created_at'],
                   revision=None, requires_decision=False, href=f'/project/{pid}#task-{entry["task_id"]}',
                   action='Открыть задачу и отчёт', body=report['body'] if 'body' in report.keys() else '')


def matches_query(item, query):
    return not query or query in ' '.join(str(item.get(k) or '') for k in
        ('project_name', 'title', 'author', 'team')).casefold()


def project_matches(project, query):
    return (not query or query in project['name'].casefold()
            or any(query in s['name'].casefold() for s in project['students'])
            or any(matches_query(item, query) for item in entries(project)))


def repeat_submission(item):
    """A saved draft increments revision too. Only an earlier decision marks a resubmission."""
    return bool(item.get('previous_decision'))


def queue_page(projects, kind='all', sort='oldest', page=1, query='', *, locate=None):
    items = [item for p in projects for item in entries(p)
             if (kind == 'all' or item['kind'] == kind or kind == 'repeat' and repeat_submission(item))
             and matches_query(item, query)]
    for item in items:
        item['date'] = sent_date(item['sent'])

    def key(item):
        dt = item['date']
        stamp = (dt.toordinal(), dt.hour, dt.minute, dt.second, dt.microsecond) if dt else (0,)*5
        if sort == 'newest':
            stamp = tuple(-n for n in stamp)
        # Decisions first, chronological order inside each group, unknown dates last.
        return (not item['requires_decision'], dt is None, stamp, item['project_id'], item['key'])

    items.sort(key=key)
    total = len(items)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    # A direct link from a class or the cabinet may be on a later page.
    position = next((i for i, item in enumerate(items) if item['key'] == locate), None) if locate else None
    following = None
    if position is not None:
        page = position // PAGE_SIZE + 1
        if total > 1:
            following = items[(position + 1) % total]['key']
    page = min(max(1, page), pages)
    start = (page - 1) * PAGE_SIZE
    selected = position if locate else (start if total else None)
    previous_key = items[selected - 1]['key'] if selected else None
    next_key = items[selected + 1]['key'] if selected is not None and selected + 1 < total else None
    return dict(items=items[start:start + PAGE_SIZE], total=total, page=page, pages=pages,
                position=selected, previous_key=previous_key, next_key=next_key,
                decisions=sum(i['requires_decision'] for i in items), start=start, following=following)


def queue_url(params, page):
    values = {k: v for k, v in params.items() if v not in ('', None)}
    values['page'] = page
    return '/teacher?' + urlencode(values) + '#review-queue'


def matches_focus(project, focus):
    if focus == 'revision':
        return project['needs_revision']
    if focus == 'review':
        return project['needs_review']
    if focus == 'done':
        return project['total'] > 0 and project['counts']['done'] == project['total']
    if focus == 'attention':
        return project['has_attention'] or project['health'] == 'attention'
    return focus == 'all' or project['health'] == focus


def render_queue(result, params, has_projects=True):
    html = ''
    scope = {k: v for k, v in params.items() if k in ('q', 'kind', 'sort', 'project', 'focus')
             and v not in ('', None) and not (k in ('kind', 'focus') and v == 'all')}
    previous_group = None
    first_decision = next((item['key'] for item in result['items'] if item['requires_decision']), None)
    for item in result['items']:
        group = 'Требуется решение' if item['requires_decision'] else 'Отчёты — информация'
        if group != previous_group:
            if not item['requires_decision']:
                html += f'<h3>{group}</h3>'
            previous_group = group
        date = item['date']
        try:
            local = date.astimezone(MOSCOW) if date else None
        except OverflowError:
            local = None
        date_html = (f'<time datetime="{date.isoformat()}">{local:%d.%m.%Y %H:%M} МСК</time>'
                     if local else 'Дата отправки не указана')
        label = {'stage': 'Этап ожидает проверки', 'defense': 'Видеозащита ожидает проверки',
                 'report': 'Информационный отчёт · решение не требуется'}[item['kind']]
        if repeat_submission(item):
            label = 'Повторная сдача' if item['kind'] == 'stage' else 'Повторная видеозащита'
        author = escape(item['author'] or 'не указан')
        team = f'<p class="t-muted">Команда: {escape(item["team"])}</p>' if item['team'] else ''
        body = f'<p class="teacher-queue-body">{escape(item["body"])}</p>' if item['body'] else ''
        material = (f'<details class="ds-queue-material"><summary>{"Отчёт и команда" if item["kind"] == "report" else "Команда проекта"}</summary>{team}{body}</details>'
                    if team or body else '')
        href = center_url(scope, item['key'], detail=True) if item['requires_decision'] else item['href']
        history = (f'<a class="action-link work-review-history" href="{item["history_href"]}" title="Есть предыдущее решение">{icon("history")} История</a>'
                   if item.get('previous_decision') else '')
        html += f'''<article class="teacher-attention-item teacher-queue-item" data-work-kind="{item['kind']}"
            data-repeat="{int(repeat_submission(item))}" data-work-key="{item['key']}"><span class="v3-submission-mark" aria-hidden="true">{icon('return' if repeat_submission(item) else 'video' if item['kind'] == 'defense' else 'review')}</span>
            <div class="v3-submission-main"><div class="queue-byline"><strong class="v3-submission-label">{label}</strong><small class="queue-code">MFL-{item['project_id']:03}</small></div><h4>{escape(item['project_name'])}</h4>
            <p class="v3-submission-type">{escape(item['title'])}</p><p class="t-muted">Автор: {author}</p>{material}</div>
            <div class="v3-submission-side"><p class="t-muted">{date_html}</p>
            <a class="{'btn' if item['key'] == first_decision else 'action-link'}" href="{escape(href, quote=True)}">{item['action']} {icon('arrow')}</a>{history}</div></article>'''
    if not result['items']:
        filtered = bool(params.get('q') or params.get('project') or params.get('focus', 'all') != 'all' or params.get('kind', 'all') != 'all')
        html += ('<div class="work-empty"><h3>Здесь появятся работы учеников</h3><p>Создайте приглашение руководителя. Ученик выберет свой проект, затем вы подтвердите сопровождение. После отправки результата здесь появится работа для проверки.</p></div>' if not has_projects else
                 '<div class="work-empty"><h3>Сейчас нет работ для проверки</h3><p>Новые результаты появятся после отправки учениками. Проекты и предыдущие решения остаются доступны ниже.</p></div>' if not filtered else
                 '<p class="t-muted">Нет работ по выбранным условиям. '
                 '<a class="action-link" href="/teacher#review-queue">Сбросить фильтры</a>. '
                 'Новые сдачи появятся после отправки учениками.</p>')
    if result['pages'] > 1:
        links = ''
        if result['page'] > 1:
            links += f'<a class="action-link" href="{escape(queue_url(params, result["page"]-1), quote=True)}">{icon('arrow-left')} Предыдущая</a>'
        links += f'<span>Страница {result["page"]} из {result["pages"]}</span>'
        if result['page'] < result['pages']:
            links += f'<a class="action-link" href="{escape(queue_url(params, result["page"]+1), quote=True)}">Следующая {icon('arrow')}</a>'
        html += f'<nav class="teacher-queue-pages" aria-label="Страницы очереди">{links}</nav>'
    return html
