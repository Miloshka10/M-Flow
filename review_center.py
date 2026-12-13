"""Teacher review workspace over existing submissions; no additional workflow store.

Routes authorize the teacher/project before calling these bounded readers. Decisions
use the original stage/defense handlers, including their write lock and revision.
"""
from datetime import datetime, timezone
from difflib import SequenceMatcher
import class_analysis
from submission_analysis import CLOUD_MODEL
from html import escape
from hashlib import sha256
import json
import re
import time
from urllib.parse import urlencode

from deadlines import format_timestamp
from grading import CRITERIA, MAX_SCORE
from interface import icon
from navigation import center_url
from material_links import safe_web_url
import project_criteria
from material_notes import link as material_note_url, open_stage_notes
from teacher_overview import visible_teacher_projects
from submission_attachments import attachment_metadata, render_attachments
from submission_analysis import render_report
from teacher_queue import WORK_KINDS, WORK_SORTS, entries, matches_query, queue_page, repeat_submission, sent_date

KINDS = dict(WORK_KINDS, all='Все на проверке')
SORTS = WORK_SORTS
WORK_KEY = re.compile(r'(?:stage-([1-9][0-9]{0,18})-([1-5])|defense-([1-9][0-9]{0,18})|report-([1-9][0-9]{0,18})-([1-9][0-9]{0,18}))\Z')


def work_project(key):
    match = WORK_KEY.fullmatch(key)
    if not match:
        raise ValueError('Некорректная ссылка на работу. Откройте её из списка.')
    return int(match[1] or match[3] or match[4])


def submission_index(conn, teacher_id, project_scope=None):
    """One query, current submission metadata only, scoped before transfer from DB."""
    scope, params = visible_teacher_projects(teacher_id, project_scope)
    rows = conn.execute(scope + '''
        SELECT h.id AS history_id,h.project_id,h.kind,h.number,h.attempt,h.recorded_at
        FROM work_history h JOIN visible_projects v ON v.id=h.project_id
        JOIN project_stages s ON s.project_id=h.project_id AND s.number=h.number AND s.revision=h.revision
        WHERE h.kind='stage' AND h.event='submit' AND s.state='review'
        UNION ALL
        SELECT h.id AS history_id,h.project_id,h.kind,h.number,h.attempt,h.recorded_at
        FROM work_history h JOIN visible_projects v ON v.id=h.project_id
        JOIN project_defenses d ON d.project_id=h.project_id AND d.revision=h.revision
        WHERE h.kind='defense' AND h.event='submit' AND d.state='submitted' ''', params)
    return {(f'stage-{r["project_id"]}-{r["number"]}' if r['kind'] == 'stage' else f'defense-{r["project_id"]}'): dict(r) for r in rows}


def inbox(projects, metadata, kind, sort, page, query='', project_id=None, *, locate=None):
    # Reuse existing chronological, bounded pagination. Reports are deliberately
    # separate: they have no accept/return workflow and must not inflate the queue.
    filtered = []
    for p in projects:
        if project_id is not None and p['id'] != project_id:
            continue
        copy = dict(p)
        for field, key in (('current_stage', f'stage-{p["id"]}-{p["current_stage"]["number"]}' if p['current_stage'] else ''),
                           ('defense', f'defense-{p["id"]}')):
            if key in metadata:
                copy[field] = dict(p[field], updated_at=metadata[key]['recorded_at'])
        filtered.append(copy)
    # queue_page's all includes informational reports; the center's all does not.
    # Filter before pagination, rather than dropping rows from an already cut page.
    if kind == 'all':
        copies = [dict(p, reports=[]) for p in filtered]
        result = queue_page(copies, kind, sort, page, query, locate=locate)
    else:
        result = queue_page(filtered, kind, sort, page, query, locate=locate)
    for item in result['items']:
        item['submission'] = metadata.get(item['key'])
        if item['submission']:
            item['date'] = sent_date(item['submission']['recorded_at'])
    return result


def context_for(conn, item, record):
    """At most one prior submission and one decision, never another stage/draft."""
    params = (item['project_id'], item['kind'], record.get('number', 0), record['revision'])
    previous = conn.execute('''SELECT * FROM work_history WHERE project_id=? AND kind=? AND number=?
        AND revision<? AND event='submit' ORDER BY revision DESC LIMIT 1''', params).fetchone()
    decision = conn.execute('''SELECT * FROM work_history WHERE project_id=? AND kind=? AND number=?
        AND revision<? AND event='return' ORDER BY revision DESC LIMIT 1''', params).fetchone()
    current_id = (item.get('submission') or {}).get('history_id')
    previous_id = previous['id'] if previous else None
    file_ids = [id_ for id_ in (current_id, previous_id) if id_ is not None] if item['kind'] == 'stage' else []
    files = attachment_metadata(conn, file_ids)
    open_notes = []
    if item['kind'] == 'stage' and current_id:
        open_notes = open_stage_notes(conn, item['project_id'], record['number'], current_id)
    return dict(previous=dict(previous) if previous else None, decision=dict(decision) if decision else None,
                current_files=files.get(current_id, ()), previous_files=files.get(previous_id, ()), open_notes=open_notes)


def connections_for(conn, teacher_id):
    # Same visibility as supervision hub; this does not authorize project reads.
    rows = conn.execute('''SELECT r.id,r.approvals_json,p.name,owner.username AS owner_name
        FROM supervision_requests r JOIN projects p ON p.id=r.project_id JOIN users owner ON owner.id=p.owner_id
        WHERE r.state='pending' AND r.expires>? AND r.owner_id=p.owner_id
        AND ((r.target_id=? AND r.owner_approved=1) OR EXISTS (
            SELECT 1 FROM project_members m WHERE m.project_id=p.id AND m.user_id=?))
        ORDER BY r.id DESC LIMIT 31''', (int(time.time()), teacher_id, teacher_id)).fetchall()
    actionable = [r for r in rows[:30] if teacher_id not in json.loads(r['approvals_json'])]
    return actionable[:3], len(rows) > 30


def wait_label(value, now=None):
    date = sent_date(value)
    if not date:
        return 'Дата отправки неизвестна'
    now = now or datetime.now(timezone.utc)
    if date > now:
        return 'Проверьте дату отправки'
    days = (now - date).days
    if days == 0:
        return 'Ожидает меньше суток'
    return f'Ожидает {days} дн.'


def material(url, label):
    if not url:
        return ''
    if not safe_web_url(url):
        return '<p class="rc-hint">Сохранённая ссылка имеет неподдерживаемый формат.</p>'
    return f'<a class="action-link rc-material" href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{escape(label)} {icon("external")}</a>'


def render_inbox(result, params, selected, explicit, reset, messages=''):
    html = f'<aside class="rc-inbox" id="review-inbox" tabindex="-1" aria-labelledby="inbox-title" data-mobile-hidden="{str(explicit).lower()}">{messages if not explicit else ""}<div class="rc-inbox-head"><h2 id="inbox-title">{"Отчёты" if params["kind"] == "report" else "Ждут решения"}</h2><span>{result["total"]}</span></div>'
    if not result['items']:
        filtered = params.get('kind') != 'all' or params.get('q') or params.get('project') or params.get('focus')
        empty = ('<h3>Нет работ по фильтру</h3>' + f'<a class="action-link" href="{reset}">Все работы</a>'
                 if filtered else '<h3>Здесь пока нет работ</h3><p>Новые сдачи появятся после отправки учениками.</p>')
        html += '<div class="rc-empty">' + icon('check') + empty + '</div>'
    html += '<ul class="rc-list">'
    for item in result['items']:
        meta = item.get('submission')
        repeat = repeat_submission(item)
        badge = 'Отчёт' if item['kind'] == 'report' else 'Повторная сдача' if repeat else 'Видеозащита' if item['kind'] == 'defense' else 'Этап'
        date = meta['recorded_at'] if meta else item['sent']
        wait = (wait_label(date) if meta else 'Время отправки неизвестно') if item['requires_decision'] else 'Решение не требуется'
        href = escape(center_url(params, item['key'], detail=True), quote=True)
        html += f'''<li><a class="rc-work" data-repeat="{int(repeat)}" data-work-key="{item['key']}" href="{href}" {('aria-current="true"' if selected and selected['key'] == item['key'] else '')}>
            <strong class="rc-work-project">{escape(item['project_name'])}</strong>
            <span class="rc-work-top"><span class="rc-badge">{badge}</span><span class="rc-wait">{wait}</span></span>
            <span class="rc-work-title">{escape(item['title'])}</span>
            <span class="rc-work-meta">{escape(item['author'] or 'Автор не указан')} · MFL-{item['project_id']:03}</span></a></li>'''
    html += '</ul>'
    if result['pages'] > 1:
        html += '<nav class="rc-pagination" aria-label="Страницы работ">'
        if result['page'] > 1:
            html += f'<a href="{escape(center_url(params, page=result["page"]-1), quote=True)}">{icon("arrow-left")} Назад</a>'
        html += f'<span>{result["page"]} / {result["pages"]}</span>'
        if result['page'] < result['pages']:
            html += f'<a href="{escape(center_url(params, page=result["page"]+1), quote=True)}">Далее {icon("arrow")}</a>'
        html += '</nav>'
    return html + '</aside>'


def render_analysis(item, context, params, token, *, editable_comment):
    model = context.get('analysis_model')
    report = context.get('analysis_report')
    error = context.get('analysis_error')
    if not (context.get('analysis_history_id') or report or error):
        return ''
    state = context.get('analysis_state')
    active = state in ('queued', 'running') and not report
    version = context.get('analysis_history_id')
    action = escape(center_url(params, item['key']) + '#submission-analysis', quote=True)
    fields = (f'<input type="hidden" name="csrf_token" value="{escape(token, quote=True)}">'
              f'<input type="hidden" name="analysis_version" value="{version}">')
    form = ''
    if active:
        resume = ('<button class="secondary" name="action" value="resume_analysis">Продолжить очередь</button>'
                  if model and state == 'queued' else '')
        form = f'''<div class="analysis-wait" data-analysis-pending role="status">{class_analysis.LABELS[state]}
            <a href="{action}">Обновить статус</a></div>
            <form method="post" action="{action}">{fields}
            {resume}<button class="secondary" name="action" value="cancel_analysis">Отменить разбор</button></form>
            <small>Можно принять решение сейчас. Уже отправленный запрос отозвать нельзя.</small>
            <script defer src="/static/review-suggestion.js?v=2"></script><script defer src="/static/analysis-status.js?v=2"></script>'''
    elif not report and model:
        retry = state in ('failed', 'stale', 'cancelled', 'interrupted')
        if retry:
            form = f'<p role="status">{class_analysis.LABELS[state]}. Можно проверить вручную или повторить запрос.</p>'
        provider = 'Groq · GPT-OSS 120B' if model == CLOUD_MODEL else 'Локальная модель · ' + escape(model)
        form += f'''<form method="post" action="{action}">{fields}<p>{provider}</p>{class_analysis.consent_field(model)}
            <button class="secondary" name="action" value="analyze">{"Повторить разбор" if retry else "Запустить ИИ-разбор"}</button>
            </form>'''
    elif not report and not error:
        return ('<details class="rc-analysis-off" id="submission-analysis"><summary>ИИ-разбор недоступен</summary>'
                '<p class="rc-hint">ИИ на сервере не настроен. Материалы можно проверить вручную.</p></details>')
    feedback = f'<p role="alert">{escape(error)}</p>' if error else ''
    output = render_report(item['project_id'], report, editable_comment=editable_comment) if report else ''
    return f'''<section class="rc-section rc-analysis" id="submission-analysis" data-version-id="{version}" aria-labelledby="analysis-title">
        <h3 id="analysis-title">ИИ-разбор сдачи</h3>
        <p class="rc-hint">Рекомендации видны только вам. Окончательное решение за вами.</p>
        {form}{feedback}{output}
        <a href="/static/teacher-review-demo.zip" download>Скачать пример для проверки (ZIP)</a></section>'''


def compare_descriptions(before, after):
    """Mark edits independently in both versions, preserving all original whitespace."""
    old = re.findall(r'\s+|\w+|[^\w\s]', before or '')
    new = re.findall(r'\s+|\w+|[^\w\s]', after or '')
    left, right = [], []
    for operation, i, j, k, end in SequenceMatcher(None, old, new).get_opcodes():
        removed = escape(''.join(old[i:j]))
        added = escape(''.join(new[k:end]))
        left.append(f'<del>{removed}</del>' if removed and operation != 'equal' else removed)
        right.append(f'<ins>{added}</ins>' if added and operation != 'equal' else added)
    empty = 'Описание не указано.'
    return ''.join(left) or empty, ''.join(right) or empty


def comment_scope(token, key, revision):
    """Opaque tab draft identifier bound to this session and this exact decision."""
    return sha256(f'review:{token}:{key}:{revision}'.encode()).hexdigest()[:32]


def review_navigation(result, params):
    back = f'<a class="action-link rc-mobile-back" href="{escape(center_url(params), quote=True)}#review-inbox">{icon("arrow-left")} К списку работ</a>'
    position = result.get('position')
    if position is None or result['total'] < 2:
        return back
    def step(key, label, symbol):
        if not key:
            return f'<span aria-hidden="true">{icon(symbol)}</span>'
        href = escape(center_url(params, key, detail=True), quote=True)
        return f'<a href="{href}" aria-label="{label}" title="{label}">{icon(symbol)}</a>'
    return f'''<nav class="rc-nav" aria-label="По очереди работ">{back}
        <div>{step(result['previous_key'], 'Предыдущая работа', 'arrow-left')}
        <span>{position + 1} из {result["total"]}</span>
        {step(result['next_key'], 'Следующая работа', 'arrow')}</div></nav>'''


def render_detail(item, record, context, params, token, explicit=False, error='', submitted=None, messages=''):
    back = context['navigation']
    html = f'<section class="rc-detail" id="review-detail" tabindex="-1" aria-labelledby="detail-title" data-mobile-hidden="{str(not explicit).lower()}">{back}{messages if explicit else ""}'
    if not item:
        explanation = ('Результат мог быть проверен другим учителем. Откройте актуальный список; история решений сохранена.' if explicit else
                       'Работ по выбранным условиям пока нет. Новые результаты появятся после отправки учениками.')
        return html + '<div class="rc-empty">' + icon('review') + '<h2 id="detail-title">' + ('Работа уже не в очереди' if explicit else 'Всё готово к новой проверке') + f'</h2><p>{explanation}</p><a class="action-link" href="{escape(center_url(params), quote=True)}">Открыть список</a></div></section>'
    pid = item['project_id']
    work = f'stage-{record["number"]}' if item['kind'] == 'stage' else 'defense'
    criteria_url = f'/project/{pid}/criteria?stage={record["number"]}#criterion-add' if item['kind'] == 'stage' else ''
    html += f'''<div class="rc-detail-head">{"<span class='eyebrow'>Отчёт о задаче</span>" if item['kind'] == 'report' else ""}
        <h2 id="detail-title">{escape(item['project_name'])}</h2><p>MFL-{pid:03} · {escape(item['title'])}</p></div>
        <div class="rc-detail-links"><a class="action-link" href="{item['href']}">{icon('folder')} Открыть в проекте</a>
        {f'<a class="action-link" href="{criteria_url}">Критерии этапа</a>' if criteria_url else ''}</div>'''
    if item['kind'] == 'report':
        return html + f'<p class="rc-hint">{escape(item["author"] or "Автор не указан")} · {format_timestamp(item["sent"])}</p><p class="rc-result">{escape(item["body"])}</p></section>'
    if record['state'] in ('review', 'submitted'):
        html += '<a class="rc-jump" href="#review-decision">К решению ↓</a>'
    meta = item.get('submission')
    date = meta['recorded_at'] if meta else item['sent']
    html += f'<p class="rc-hint">Автор: {escape(item["author"] or "не указан")} · {"Отправлено" if meta else "Обновлено"}: {format_timestamp(date)}{(" · " + wait_label(date)) if meta else ""}</p>'
    if not meta:
        html += '<p class="rc-hint">Показана дата обновления. Дата сдачи неизвестна.</p>'
    result = record.get('result', '') if item['kind'] == 'stage' else record.get('description', '')
    url = record.get('presentation_url', '') if item['kind'] == 'stage' else record.get('video_url', '')
    previous = context.get('previous')
    decision = context.get('decision')
    comment = decision['comment'] if decision else record.get('teacher_comment')
    if comment:
        html += f'<aside class="rc-comment"><h3>Замечание к предыдущей сдаче</h3><p class="rc-result">{escape(comment)}</p><p class="rc-hint">{(escape(decision["actor_name"]) + " · " + format_timestamp(decision["recorded_at"])) if decision else " Ранее сохранённое замечание; точная история неизвестна."}</p></aside>'
    current_files, previous_files = context.get('current_files', ()), context.get('previous_files', ())
    current_attachments = render_attachments(pid, current_files, other_files=previous_files if previous else None)
    html += '<div class="rc-section"><h3>' + ('Сравнение отправок' if previous else 'Текущая работа') + '</h3>'
    if previous:
        old_text, new_text = compare_descriptions(previous['result'], result)
        if (previous['result'] or '') == (result or ''):
            html += '<p class="rc-hint">Текст описания без изменений.</p>'
        previous_attachments = render_attachments(pid, previous_files, other_files=current_files, previous=True)
        html += f'<div class="rc-comparison"><article class="rc-version" data-version="previous"><h4>Предыдущая сдача</h4><small>{format_timestamp(previous["recorded_at"])}</small><p class="rc-result">{old_text}</p>{material(previous["resource_url"], "Материал прошлой сдачи")}{previous_attachments}</article><article class="rc-version" data-version="current"><h4>Новая сдача</h4><small>{format_timestamp(date)}</small><p class="rc-result">{new_text}</p>{material(url, "Открыть презентацию" if item["kind"] == "stage" else "Смотреть видеозащиту")}{current_attachments}</article></div>'
    else:
        html += f'<p class="rc-result" data-version="current">{escape(result or "Описание не указано.")}</p>{material(url, "Открыть презентацию" if item["kind"] == "stage" else "Смотреть видеозащиту")}{current_attachments}<p class="rc-hint">Предыдущих сдач в истории нет.</p>'
    html += '</div>'
    open_notes = context.get('open_notes', ())
    if open_notes:
        html += f'<details class="rc-history rc-file-notes" open><summary>Открытые замечания к файлам · {len(open_notes)}</summary><ul>'
        for note in open_notes:
            target = material_note_url(pid, note['attachment_id'], note['page'], note['id'])
            html += (f'<li><a href="{target}">{escape(note["filename"])} · стр. {note["page"]} · '
                     f'сдача №{note["attempt"]}</a><p class="rc-result">{escape(note["message"])}</p></li>')
        html += '</ul></details>'
    html += f'<div class="rc-detail-links"><a class="action-link" href="/project/{pid}/history?work={work}">{icon("history")} Вся история этой работы</a></div>'
    criteria = ''.join(f'<li>{escape(label)} <span>до {maximum}</span></li>' for _, label, maximum in CRITERIA)
    html += f'<details class="rc-history"><summary>Критерии итоговой оценки</summary><p class="rc-hint">Личные оценки выставляются отдельно. Максимум — {MAX_SCORE} баллов.</p><ul class="rc-criteria">{criteria}</ul><a class="action-link" href="/project/{pid}/assessment">Перейти к личным оценкам {icon("arrow")}</a></details>'
    editable = record['state'] in ('review', 'submitted')
    html += render_analysis(item, context, params, token, editable_comment=editable)
    same_version = submitted is None or submitted.get('revision') == str(record['revision'])
    if error:
        html += f'<p class="error" role="alert">{escape(error)}</p>'
    if submitted is not None and (not editable or not same_version):
        html += f'<aside class="rc-comment"><h3>Ваш комментарий не сохранён</h3><p class="rc-result">{escape(submitted.get("teacher_comment", ""))}</p><p>Скопируйте его при необходимости. Повторное решение для изменённой работы не отправлено.</p></aside>'
    if editable:
        value = submitted.get('teacher_comment', '') if submitted is not None and same_version else ''
        html += f'''<form class="rc-decision" method="post" action="{escape(center_url(params, item['key'], detail=True), quote=True)}" data-guard-draft data-draft-unsaved="{int(bool(value))}" data-comment-draft="{comment_scope(token, item['key'], record['revision'])}">
            <h3 id="review-decision" tabindex="-1">Ваше решение</h3><input type="hidden" name="csrf_token" value="{escape(token, quote=True)}"><input type="hidden" name="revision" value="{record['revision']}">'''
        if item['kind'] == 'stage':
            html += f'<input type="hidden" name="number" value="{record["number"]}">'
        fields = project_criteria.review_fields(pid, context.get('criteria', ()), current_files,
                                                submitted if same_version else None, context.get('analysis_report'))
        hint = ('Для возврата достаточно замечания к критерию или общего комментария.' if fields
                else 'Для возврата напишите, что исправить. Для принятия комментарий необязателен. До 2000 символов.')
        checked = ' checked' if submitted is None or submitted.get('advance') == '1' else ''
        advance = (f'<label class="rc-advance"><input type="checkbox" name="advance" value="1"{checked}>'
                   'После решения открыть следующую работу</label>' if context.get('following') else '')
        html += f'''{fields}<label for="review-comment">Комментарий ученикам</label><span class="rc-length" data-comment-length aria-hidden="true"></span><p class="rc-hint" id="comment-hint">{hint}</p>
            <textarea id="review-comment" name="teacher_comment" rows="4" maxlength="2000" aria-describedby="comment-hint" placeholder="Что получилось и что нужно улучшить">{escape(value)}</textarea>
            {advance}<div class="rc-decision-actions"><button name="action" value="accept" data-ui-icon="check">Принять {"этап" if item['kind'] == 'stage' else 'видеозащиту'}</button><button class="secondary" name="action" value="return" data-ui-icon="return">На доработку</button></div>
            <p class="rc-hint">Ученики получат уведомление.</p></form>'''
    else:
        html += '<p class="rc-hint">Работа уже не ожидает решения. Обновите очередь.</p>'
    return html + '</section>'


def render_center(projects, result, selected, record, context, params, token, connections, explicit=False,
                  error='', submitted=None, *, source=None, messages=''):
    counts = {'stage': 0, 'defense': 0}
    repeats = 0
    for project in projects:
        if params.get('project') and project['id'] != params['project']:
            continue
        for item in entries(project):
            if item['kind'] in counts and matches_query(item, params['q'].casefold()):
                counts[item['kind']] += 1
                repeats += repeat_submission(item)
    scope = {key: params[key] for key in ('group', 'assignment', 'class_view', 'class_page', 'roster', 'class_q') if key in params}
    reset = escape(center_url(scope), quote=True)
    hidden = ''.join(f'<input type="hidden" name="{key}" value="{escape(str(value), quote=True)}">' for key, value in scope.items())
    if source:
        back_href, group_name, assignment_title = source
        caption = '<p class="rc-hint">' + ' · '.join(escape(value) for value in (group_name, assignment_title) if value) + '</p>'
        back_label = 'К заданию' if assignment_title else 'К классу'
    else:
        cabinet = {k: v for k, v in params.items() if k in ('q', 'kind', 'sort', 'project', 'focus', 'page')
                   and v not in ('', None, 'all', 'oldest') and not (k == 'page' and v == 1)}
        back_href = '/teacher' + ('?' + urlencode(cabinet) + '#review-queue' if cabinet else '')
        back_label, caption = 'В кабинет', ''
    context['navigation'] = review_navigation(result, params)
    context['following'] = result.get('following')
    if selected and not explicit and result['total'] > 1:
        context['following'] = True
    tabs = {**scope, **{k: params[k] for k in ('q', 'project', 'sort', 'focus') if params.get(k)}}
    stats = ''
    for kind, number, label, symbol in (('all', sum(counts.values()), 'Все', 'review'),
                                        ('stage', counts['stage'], 'Этапы', 'stages'),
                                        ('defense', counts['defense'], 'Видеозащиты', 'video'),
                                        ('repeat', repeats, 'Повторные', 'return')):
        if kind == 'repeat' and not number and params['kind'] != kind:
            continue
        stats += f'<a class="rc-stat" href="{escape(center_url(dict(tabs, kind=kind)), quote=True)}" {("aria-current=\"true\"" if params["kind"] == kind else "")}>{icon(symbol)}{label} <strong>{number}</strong></a>'
    options = lambda items, value: ''.join(f'<option value="{escape(str(k), quote=True)}" {("selected" if str(k) == str(value) else "")}>{escape(v)}</option>' for k, v in items)
    project_options = options([('', 'Все проекты')] + [(p['id'], p['name']) for p in projects], params.get('project', ''))
    filtered = bool(params['q'] or params.get('project') or params.get('focus') or params['sort'] != 'oldest')
    if params.get('focus'):
        hidden += f'<input type="hidden" name="focus" value="{params["focus"]}">'
    html = f'''<div class="rc-heading"><div><h1>Центр проверки</h1>{caption}</div><a class="back" href="{escape(back_href, quote=True)}">{icon('arrow-left')} {back_label}</a></div>
        <div class="rc-toolbar"><nav class="rc-stats" aria-label="Работы на проверке">{stats}</nav>
        <a class="action-link" href="{escape(center_url(dict(tabs, kind='report')), quote=True)}" {'aria-current="true"' if params['kind'] == 'report' else ''}>Отчёты о задачах</a></div>
        <details class="rc-filter-panel" {'open' if filtered else ''}><summary data-ui-icon="filter">Поиск и фильтры{' · применены' if filtered else ''}</summary><form class="rc-filters" method="get">{hidden}<label>Поиск<input type="search" name="q" value="{escape(params['q'], quote=True)}" placeholder="Проект, ученик или работа"></label>
        <label>Проект<select name="project">{project_options}</select></label><label>Работы<select name="kind">{options(KINDS.items(), params['kind'])}</select></label><label>Порядок<select name="sort">{options(SORTS.items(), params['sort'])}</select></label><button data-ui-icon="filter">Показать</button><a class="action-link" href="{reset}">Сбросить</a></form></details>
        <div class="rc-layout">{render_inbox(result, params, selected, explicit, reset, messages)}{render_detail(selected, record, context, params, token, explicit, error, submitted, messages)}</div>'''
    if connections is None:
        return html
    requests, more = connections
    if not requests and not more:
        return html
    html += '<section class="rc-connections"><h2>Согласование руководства</h2>'
    for row in requests:
        html += f'<p><strong>{escape(row["name"])}</strong> · {escape(row["owner_name"])} <a class="action-link" href="/supervision#request-{row["id"]}">Рассмотреть {icon("arrow")}</a></p>'
    if more:
        html += '<p class="rc-hint">Показана часть последних запросов. Все согласования доступны по ссылке ниже.</p>'
    return html + f'<a class="action-link" href="/supervision">Все согласования {icon("arrow")}</a><a class="action-link" href="/groups">{icon("groups")} Обзор учебных групп</a></section>'
