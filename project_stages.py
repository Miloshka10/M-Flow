"""Пять последовательных этапов проекта, отдельно от задач и итоговых баллов."""
from interface import icon
from attachment_text import OFFICE, PLAIN, RICH

from hashlib import sha256
from html import escape
from material_links import safe_web_url
from project_rules import has_project_teacher, TEACHER_REQUIRED
from database import execute_schema, begin_project_write
from notifications import notify_project
from navigation import stage_feedback_url
import project_criteria
from teacher_supervision import participant
from deadlines import format_timestamp
from work_history import before_change, record_change
from submission_attachments import FILE_COUNT, FILE_SIZE, LIMIT_TEXT, TOTAL_SIZE, save_attachments

STAGES = (
    (1, "Выбор темы и согласование с учителем"),
    (2, "Работа над проектом — 1"),
    (3, "Работа над проектом — 2"),
    (4, "Работа над проектом — 3"),
    (5, "Подготовка документации: презентация и описание проекта"),
)
STATE_LABELS = {"todo": "Не начат", "progress": "В работе", "review": "На проверке", "done": "Принят учителем"}
STAGE_DESCRIPTIONS = {
    1: "Сформулируйте тему, цель и ожидаемый результат. Согласуйте их с учителем.",
    2: "Опишите первый результат работы и выбранные способы решения задачи.",
    3: "Покажите развитие проекта: что сделано, проверено и что осталось улучшить.",
    4: "Подготовьте результат работы и объясните, как он решает задачу проекта.",
    5: "Подготовьте описание проекта и доступную учителю ссылку на презентацию.",
}


def stage_needs_revision(stage):
    # Return is stored as progress; no schema migration or synthetic history.
    return bool(stage['state'] == 'progress' and stage.get('reviewed_by'))


def stage_label(stage, current_number=None):
    if current_number is not None and stage['number'] > current_number:
        return 'Заблокирован'
    return 'Нужна доработка' if stage_needs_revision(stage) else STATE_LABELS[stage['state']]


def initialize_stages(conn):
    execute_schema(conn, """CREATE TABLE IF NOT EXISTS project_stages (
        project_id INTEGER NOT NULL REFERENCES projects(id),
        number INTEGER NOT NULL CHECK(number BETWEEN 1 AND 5),
        state TEXT NOT NULL CHECK(state IN ('progress', 'review', 'done')),
        result TEXT NOT NULL DEFAULT '',
        presentation_url TEXT NOT NULL DEFAULT '',
        teacher_comment TEXT NOT NULL DEFAULT '',
        submitted_by INTEGER REFERENCES users(id),
        reviewed_by INTEGER REFERENCES users(id),
        revision INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL DEFAULT (CAST(CURRENT_TIMESTAMP AS TEXT)),
        PRIMARY KEY(project_id, number)
    )""")


def get_stages(conn, project_id):
    return stages_from_rows(conn.execute("""
        SELECT s.*, author.username AS author_name, reviewer.username AS reviewer_name
        FROM project_stages s LEFT JOIN users author ON author.id=s.submitted_by
        LEFT JOIN users reviewer ON reviewer.id=s.reviewed_by
        WHERE s.project_id=? ORDER BY s.number""", (project_id,)))


def stages_from_rows(rows):
    """Complete the five stages from either single-project or batched rows."""
    stored = {row["number"]: dict(row) for row in rows}
    stages = []
    for number, title in STAGES:
        stage = dict(number=number, title=title, state="todo", result="", presentation_url="",
                     teacher_comment="", revision=0, author_name=None, reviewer_name=None, updated_at="")
        stage.update(stored.get(number, {}))
        stages.append(stage)
    return stages


def stage_summary(stages):
    completed = sum(stage["state"] == "done" for stage in stages)
    current = next((stage for stage in stages if stage["state"] != "done"), None)
    return completed, current


def change_stage(conn, project_id, user, form, *, attachments=()):
    """Caller checks project membership and CSRF. Transaction prevents lost updates."""
    begin_project_write(conn, project_id)
    try:
        if not participant(conn, project_id, user['id']):
            raise ValueError('Доступ к проекту изменился. Откройте главную страницу; сохранение недоступно.')
        stages = get_stages(conn, project_id)
        _, current = stage_summary(stages)
        if current is None:
            raise ValueError("Все пять этапов уже приняты учителем.")
        if form.get("number") != str(current["number"]):
            raise ValueError("Этапы проходят по порядку. Обновите страницу и откройте текущий этап.")
        if form.get("revision") != str(current["revision"]):
            raise ValueError("Этап уже изменён другим участником. Обновите страницу перед сохранением.")
        action = form.get("action")
        criteria = project_criteria.for_stage(conn, project_id, current['number'])
        responses, decisions = [], []
        if attachments and (user['role'] != 'student' or action != 'submit'):
            raise ValueError('Приложить файлы можно при отправке этапа.')
        result, url, comment = current["result"], current["presentation_url"], current["teacher_comment"]
        submitted_by = current.get("submitted_by")
        reviewed_by = current.get("reviewed_by")
        if user["role"] == "student":
            if action not in ("save", "submit") or current["state"] not in ("todo", "progress"):
                raise ValueError("Ученик может сохранять и отправлять только текущий этап в работе.")
            result = form.get("result", "").strip()
            url = form.get("presentation_url", "").strip() if current["number"] == 5 else ""
            if len(result) > 5000 or len(url) > 2000:
                raise ValueError("Описание — до 5000 символов, ссылка — до 2000 символов.")
            if url:
                if not safe_web_url(url):
                    raise ValueError("Укажите полную ссылку на презентацию с https:// или http://, без логина и пароля в адресе.")
            if action == "submit" and (not result or (current["number"] == 5 and not url)):
                raise ValueError("Для проверки заполните результат этапа; на пятом этапе нужны описание и ссылка на презентацию.")
            if action == "submit" and not has_project_teacher(conn, project_id):
                raise ValueError(TEACHER_REQUIRED)
            responses = project_criteria.response_values(form, criteria, attachments, action)
            state = "review" if action == "submit" else "progress"
            submitted_by = user["id"]
        elif user["role"] == "teacher":
            if action not in ("accept", "return") or current["state"] != "review":
                raise ValueError("Учитель может принять или вернуть только этап, отправленный на проверку.")
            comment = form.get("teacher_comment", "").strip()
            submission_id = project_criteria.submitted_history_id(conn, project_id, current) if criteria else None
            decisions = project_criteria.decision_values(conn, form, criteria, submission_id, action)
            if not comment and action == 'return' and any(d[2] == 'revise' for d in decisions):
                comment = 'Откройте замечания по критериям этапа.'
            if len(comment) > 2000 or (action == "return" and not comment):
                raise ValueError("При возврате укажите, что исправить. Комментарий — до 2000 символов.")
            reviewed_by = user["id"]
            state = "done" if action == "accept" else "progress"
        else:
            raise ValueError("Недопустимая роль участника.")
        before_change(conn, project_id, 'stage', current['number'], current)
        conn.execute("""INSERT INTO project_stages
            (project_id, number, state, result, presentation_url, teacher_comment, submitted_by, reviewed_by, revision)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(project_id, number) DO UPDATE SET
            state=excluded.state, result=excluded.result, presentation_url=excluded.presentation_url,
            teacher_comment=excluded.teacher_comment, submitted_by=excluded.submitted_by,
            reviewed_by=excluded.reviewed_by, revision=excluded.revision, updated_at=CAST(CURRENT_TIMESTAMP AS TEXT)""",
            (project_id, current["number"], state, result, url, comment, submitted_by, reviewed_by, current["revision"] + 1))
        history_id = record_change(conn, project_id, 'stage', current['number'], action,
                                   dict(current, state=state, result=result, presentation_url=url,
                                        teacher_comment=comment, submitted_by=submitted_by, reviewed_by=reviewed_by), user)
        if action == 'save':
            project_criteria.save_responses(conn, None, responses)
        if action == 'submit':
            if attachments:
                save_attachments(conn, history_id, attachments)
            project_criteria.save_responses(conn, history_id, responses)
            notify_project(conn, project_id, 'teacher',
                f'stage:{project_id}:{current["number"]}:{current["revision"] + 1}',
                f'Этап {current["number"]} отправлен на проверку', '', f'/project/{project_id}/stages#stage-{current["number"]}')
        elif action in ('accept', 'return'):
            project_criteria.save_decisions(conn, history_id, decisions)
            target = (stage_feedback_url(project_id, current['number'], history_id) if action == 'return'
                      else f'/project/{project_id}/stages#stage-{current["number"]}')
            notify_project(conn, project_id, 'student',
                f'stage:{project_id}:{current["number"]}:{current["revision"] + 1}',
                f'Этап {current["number"]}: ' + ('принят' if action == 'accept' else 'нужна доработка'),
                comment, target)
        conn.commit()
        return {"save": "Результат этапа сохранён.", "submit": "Этап отправлен учителю на проверку.",
                "accept": "Этап принят. Следующий этап открыт.", "return": "Этап возвращён на доработку."}[action] if not (action == "accept" and current["number"] == 5) else "Все пять этапов проекта приняты!"
    except Exception:
        conn.rollback()
        raise


def presentation_link(url):
    if safe_web_url(url):
        return f'<p><a class="action-link" href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">Открыть презентацию {icon('external')}</a></p>'
    if url:
        return '<p>Формат сохранённой ссылки на презентацию не поддерживается.</p>'
    return ''


def render_stages(stages, user, token, submitted=None, has_teacher=True, project_id=None,
                  only_number=None, compact=False, return_to=None, criteria_by_stage=None, criterion_files=(), upload_names=(), inline_editor=False):
    completed, current = stage_summary(stages)
    current_number = current["number"] if current else None
    html = '' if compact else f'<p class="stage-summary">Принято {completed} из 5 этапов · {completed * 20}%</p><div class="stage-timeline">'
    if user['role'] == 'student' and not has_teacher and not inline_editor:
        html += f'<p role="alert">{TEACHER_REQUIRED}</p>'
    for stage in stages:
        number = stage["number"]
        if only_number is not None and number != only_number:
            continue
        criteria = (criteria_by_stage or {}).get(number, ())
        locked = current_number is not None and number > current_number
        label = stage_label(stage, current_number)
        explanation = f'Откроется после принятия этапа {number - 1} учителем.' if locked else STAGE_DESCRIPTIONS[number]
        html += (f'<section class="pw-result-card"><h3>{"Описание проекта" if number == 5 else "Результат этапа"}</h3><p class="pw-state">{label}</p>' if compact else
                 f'<section id="stage-{number}" class="stage-card {stage["state"]} {"locked" if locked else ""}"><div class="stage-heading"><span class="stage-number">{number}</span><h2>{escape(stage["title"])}</h2></div><p>{label}</p><p>{explanation}</p>')
        if locked and compact:
            html += f'<p>{explanation}</p>'
        if stage["result"] and not (inline_editor and user["role"] == "student" and stage["state"] in ("todo", "progress")):
            html += ('' if compact else f'<h3>{"Описание проекта" if number == 5 else "Результат этапа"}</h3>') + f'<p class="stage-text" tabindex="0" aria-label="Текст результата этапа {number}">{escape(stage["result"])}</p>'
        html += presentation_link(stage["presentation_url"])
        if stage.get("author_name"):
            html += f'<small class="work-result-meta">Автор результата: {escape(stage["author_name"])} · {"Отправлено" if stage["state"] == "review" else "Обновлено"}: {format_timestamp(stage["updated_at"])}</small>'
        reviewer = f'<p>{"Учитель предыдущей сдачи" if stage["state"] == "review" else "Учитель"}: {escape(stage["reviewer_name"])}</p>' if stage.get('reviewer_name') else ''
        comment_html = ''
        if stage["teacher_comment"]:
            heading = 'Новая версия ещё не проверена. Замечание:' if stage['state'] == 'review' else 'Комментарий учителя:'
            comment_html = f'<p class="stage-text stage-comment" tabindex="0">{heading} {escape(stage["teacher_comment"])}</p>'
        elif stage['state'] == 'done' or stage_needs_revision(stage):
            comment_html = '<p>Учитель не оставил комментарий.</p>'
        if compact and stage['state'] == 'review' and (reviewer or comment_html):
            html += f'<details class="work-previous-feedback"><summary>Замечание к предыдущей сдаче</summary>{reviewer}{comment_html}</details>'
        else:
            html += reviewer + comment_html
        if stage['state'] == 'done':
            next_url = (f'/next/project/{stage["project_id"]}?stage={current_number}' if inline_editor and current_number
                        else f'/project/{stage["project_id"]}/preparation' if inline_editor else f'/project/{stage["project_id"]}')
            next_label = 'К следующему этапу' if current_number else 'К подготовке защиты'
            html += f'<p><a href="{next_url}">{next_label} {icon('arrow')}</a></p>'
        pid = stage.get('project_id', project_id)
        if user['role'] == 'student' or stage['state'] != 'review':
            html += project_criteria.current_summary(pid, criteria)
        if number == current_number:
            values = submitted or stage
            student_can_edit = user["role"] == "student" and stage["state"] in ("todo", "progress")
            draft_attr = ''
            if student_can_edit:
                scope = sha256(f'stage:{token}:{user["id"]}:{pid}:{number}'.encode()).hexdigest()[:32]
                draft_attr = f' data-stage-draft="{user["id"]}:{pid}:{number}" data-draft-scope="{scope}"'
            prefix = f'<form method="post" action="/project/{pid}/stages" data-guard-draft{draft_attr} data-draft-unsaved="{int(submitted is not None)}"><input type="hidden" name="csrf_token" value="{token}"><input type="hidden" name="number" value="{number}"><input type="hidden" name="revision" value="{stage["revision"]}">'
            if return_to:
                prefix += f'<input type="hidden" name="return_to" value="{escape(return_to, quote=True)}">'
            if student_can_edit:
                instructions = ('Сохраните черновик или отправьте готовый результат учителю.' if not stage_needs_revision(stage)
                                else 'Учитель получит исправленный результат после повторной отправки.')
                if compact and not inline_editor:
                    html += f'<details class="pw-editor" {"open" if submitted is not None else ""}><summary data-ui-icon="edit">{"Доработать результат" if stage_needs_revision(stage) else "Редактировать черновик" if stage["result"] else "Добавить результат"}</summary><div class="pw-editor-content"><h2>Результат этапа {number}</h2>'
                    if stage_needs_revision(stage) and stage['teacher_comment']:
                        html += f'<p class="stage-comment">Что исправить: {escape(stage["teacher_comment"])}</p>'
                html += f'<p class="pw-form-hint">{instructions}</p>'
                result_label = "Выбранная тема" if number == 1 else "Описание проекта" if number == 5 else "Что сделано на этом этапе"
                html += prefix + f'<label class="stage-writing">{result_label}<textarea name="result" rows="5" maxlength="5000">{escape(values.get("result", ""))}</textarea></label>'
                if number == 5:
                    html += f'<label>Ссылка на презентацию<input type="url" name="presentation_url" maxlength="2000" placeholder="https://…" value="{escape(values.get("presentation_url", ""), quote=True)}"></label><p>Откройте учителю доступ к презентации.</p>'
                names = ', '.join(escape(name) for name in upload_names[:FILE_COUNT])
                reselect = (f'<p>Выберите вложения заново: {names}.</p>' if names else '')
                save_icon = icon('save') if inline_editor else ''
                send_icon = icon('send') if inline_editor else ''
                html += f'''<label class="stage-attach">Файлы для сдачи<input type="file" name="attachments" multiple
                    aria-describedby="attachment-help-{number} attachment-error-{number}"
                    data-text-types="{' '.join(sorted(OFFICE | PLAIN | {'xlsx'}))}" data-image-types="{' '.join(sorted(RICH - {'xlsx', 'pdf'}))}"
                    data-file-count="{FILE_COUNT}" data-file-limit="{FILE_SIZE}" data-total-limit="{TOTAL_SIZE}"></label>
                    <p class="work-field-hint" id="attachment-help-{number}">{LIMIT_TEXT} Файлы сохраняются при отправке.</p>
                    <p class="attachment-error error" id="attachment-error-{number}" role="alert" hidden></p>
                    {reselect}{project_criteria.student_fields(criteria, submitted, upload_names)}
                    <div class="stage-actions"><button name="action" value="save" data-ui-icon="save">{save_icon}Сохранить черновик</button>
                    <button name="action" value="submit" formenctype="multipart/form-data" {"disabled" if not has_teacher else ""}>{send_icon}{"Отправить исправления" if stage_needs_revision(stage) else "Отправить учителю"}</button></div></form>'''
                if compact and not inline_editor:
                    html += '</div></details>'
            elif user["role"] == "teacher" and stage["state"] == "review":
                comment = submitted.get('teacher_comment', '') if submitted is not None else ''
                fields = project_criteria.review_fields(pid, criteria, criterion_files, submitted)
                hint = ('Для возврата укажите общий комментарий или замечание к критерию.' if fields
                        else 'Для возврата на доработку комментарий обязателен.')
                html += '<h4 class="work-decision-heading">Решение по этапу</h4>' + prefix + fields + f'<label>Комментарий учителя<textarea name="teacher_comment" rows="3" maxlength="2000" aria-describedby="review-comment-hint-{number}">{escape(comment)}</textarea></label><p class="work-field-hint" id="review-comment-hint-{number}">{hint}</p><div class="stage-actions"><button name="action" value="accept">{"Согласовать тему" if number == 1 else "Принять этап"}</button><button name="action" value="return" data-ui-icon="return">Вернуть на доработку</button></div></form>'
            else:
                html += f'<p>{"Результат на проверке." if stage["state"] == "review" else "Ожидается результат от учеников проекта."}</p>'
        pid = stage.get('project_id', project_id)
        if pid is not None:
            html += f'<p><a class="action-link" href="/project/{pid}/history?work=stage-{number}">История этапа {icon('arrow')}</a></p>'
        html += '</section>'
    return html + ('' if compact else '</div>')
