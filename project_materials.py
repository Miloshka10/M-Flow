"""Member-only index of submitted files, links and immutable version pairs."""
from collections import Counter
from urllib.parse import urlencode, urlsplit

from attachment_text import SUPPORTED_EXTENSIONS, extension
from deadlines import format_timestamp
from material_links import safe_web_url
from navigation import bounded_page, page_links
from submission_attachments import attachment_metadata, render_attachments
from work_history import WORKS

PAGE_SIZE = 12
SCOPES = {'latest': 'Последние сдачи', 'all': 'Все версии', 'notes': 'С замечаниями'}
# Provided also on the content queries, so a change in membership cannot expose
# a file after a project header has been read.
MEMBER = """EXISTS (SELECT 1 FROM projects p WHERE p.id=h.project_id AND
    (p.owner_id=? OR EXISTS (SELECT 1 FROM project_members m
     WHERE m.project_id=p.id AND m.user_id=?)))"""


def material_url(pid, work, scope, query):
    args = {'work': work, 'scope': scope}
    if query:
        args['q'] = query
    return f'/project/{pid}/materials?' + urlencode(args)


def load_materials(conn, pid, uid, args):
    """Read metadata only. Count all matching versions, keep just the requested page.

    Ranking submissions before joining files is intentional. A removed file
    belongs to its original attempt and must never appear in the latest one.
    """
    work = args.get('work', 'all')
    scope = args.get('scope', 'latest')
    if work not in WORKS or scope not in SCOPES:
        raise ValueError('Выберите этап и набор версий.')
    q = args.get('q', '').strip()[:100]
    needle = q.casefold()
    number = -1 if work == 'all' else 0 if work == 'defense' else int(work[-1])
    page = bounded_page(args.get('page', '1'))
    params = (pid, uid, uid, number, number)
    sql = f"""WITH sent AS (
            SELECT h.id,h.number,h.attempt,h.recorded_at,h.resource_url,h.author_name,h.kind,
                   MAX(h.id) OVER (PARTITION BY h.kind,h.number) AS latest_id
            FROM work_history h
            WHERE h.project_id=? AND h.event='submit' AND {MEMBER} AND (?=-1 OR h.number=?)
        )
        SELECT s.*,a.id AS file_id,a.filename,a.size,n.id AS note_id,n.page AS note_page
        FROM sent s LEFT JOIN submission_attachments a ON a.history_id=s.id AND s.kind='stage'
        LEFT JOIN material_notes n ON n.id=(
            SELECT MIN(m.id) FROM material_notes m WHERE m.attachment_id=a.id AND m.resolved_file IS NULL)
        ORDER BY s.id DESC,a.id"""
    counts, page_rows = Counter(), []
    start = (page - 1) * PAGE_SIZE
    def add(row, name, url, *, link=False):
        if needle and needle not in (name + ' ' + row['author_name'] + (' ' + url if link else '')).casefold():
            return
        current = row['id'] == row['latest_id']
        note = None if link else row['note_id']
        counts['all'] += 1
        counts['latest'] += int(current)
        counts['notes'] += int(note is not None)
        if (scope == 'latest' and not current) or (scope == 'notes' and note is None):
            return
        if not start < counts[scope] <= start + PAGE_SIZE:
            return
        ext = '' if link else extension(name)
        preview = not link and ext in SUPPORTED_EXTENSIONS
        size = '' if link else f'{(row["size"] + 1023) // 1024} КБ' if row['size'] >= 1024 else f'{row["size"]} Б'
        note_url = f'{url}/preview?page={row["note_page"]}#note-{note}' if note else ''
        page_rows.append(dict(name=name, href=url + '/preview' if preview else url,
                              url=url, link=link, size=size, preview=preview, note=note_url,
                              work=work_key(row),
                              when=format_timestamp(row['recorded_at']), current=current,
                              entry=row['id'], author=row['author_name'], attempt=row['attempt']))

    seen = None
    for row in conn.execute(sql, params):
        if seen != row['id'] and safe_web_url(row['resource_url']):
            label = 'Видеозащита' if row['kind'] == 'defense' else 'Презентация'
            add(row, label + ' · ' + urlsplit(row['resource_url']).hostname, row['resource_url'], link=True)
        seen = row['id']
        if row['file_id'] is not None:
            add(row, row['filename'], f'/project/{pid}/attachments/{row["file_id"]}')
    pages = max(1, (counts[scope] + PAGE_SIZE - 1) // PAGE_SIZE)
    tabs = [(key, title, counts[key], material_url(pid, work, key, q)) for key, title in SCOPES.items()]
    filters = dict(work=work, scope=scope)
    if q:
        filters['q'] = q
    links = page_links(f'/project/{pid}/materials', page, page < pages, filters, '#files', page_total=pages)
    return dict(rows=page_rows, tabs=tabs, work=work, scope=scope, query=q, links=links,
                beyond=page > pages, first=material_url(pid, work, scope, q),
                all_url=material_url(pid, work, 'all', q), total=counts['all'])


def work_key(row):
    return 'defense' if row['kind'] == 'defense' else 'stage-' + str(row['number'])


def load_comparison(conn, pid, uid, entry, base=None):
    """Only real submissions of the same project and same stage may form a pair."""
    columns = 'h.id,h.kind,h.number,h.attempt,h.recorded_at,h.author_name,h.result,h.resource_url'
    where = f"h.project_id=? AND h.event='submit' AND {MEMBER}"
    current = conn.execute(f'SELECT {columns} FROM work_history h WHERE {where} AND h.id=?',
                           (pid, uid, uid, entry)).fetchone()
    if not current:
        return None
    where += ' AND h.kind=? AND h.number=? AND h.id<?'
    params = (pid, uid, uid, current['kind'], current['number'], entry)
    choice = ' AND h.id=?' if base is not None else ''
    earlier = conn.execute(f"""SELECT {columns} FROM work_history h WHERE {where}{choice}
        ORDER BY h.id DESC LIMIT 1""", (*params, base) if choice else params).fetchone()
    if not earlier:
        return None
    options = conn.execute(f"""SELECT h.id,h.attempt,h.recorded_at FROM work_history h
        WHERE {where} ORDER BY h.id DESC LIMIT 24""", params).fetchall()
    if all(r['id'] != earlier['id'] for r in options):
        options = [*options, earlier]
    feedback = conn.execute(f"""SELECT h.comment,h.actor_name FROM work_history h
        WHERE h.project_id=? AND {MEMBER} AND h.kind=? AND h.number=? AND h.id<?
          AND h.id>? AND h.attempt=? AND h.event='return' ORDER BY h.id DESC LIMIT 1""",
        (*params, earlier['id'], earlier['attempt'])).fetchone()
    files = attachment_metadata(conn, [earlier['id'], current['id']])
    old, new = files.get(earlier['id'], ()), files.get(current['id'], ())
    def fingerprint(items):
        return {r['filename']: r['sha256'] for r in items}
    left, right = fingerprint(old), fingerprint(new)
    file_changes = sum(left.get(k) != right.get(k) for k in left.keys() | right.keys())
    return dict(previous=earlier, current=current, options=options, work=work_key(current),
                feedback=feedback, file_changes=file_changes, text_changed=earlier['result'] != current['result'],
                link_changed=earlier['resource_url'] != current['resource_url'],
                old_files=render_attachments(pid, old, other_files=new, previous=True),
                new_files=render_attachments(pid, new, other_files=old))
