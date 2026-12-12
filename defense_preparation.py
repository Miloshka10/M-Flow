"""Shared speaking notes and a read-only view of existing project materials."""
from html import escape
from material_links import safe_web_url

from database import execute_schema, begin_project_write
from deadlines import format_timestamp
from interface import icon
from project_stages import stage_label, stage_summary
from grading import MAX_SCORE, load_scores, summarize
from navigation import center_url, stage_editor_url
from teacher_supervision import participant
from teamwork import hidden_token
from video_defense import DEFENSE_STATES


POINTS = (
    ('problem', 'Проблема', 'Какую проблему вы заметили и кому важно её решить?',
     'Начните с конкретной ситуации или наблюдения.'),
    ('goal', 'Цель', 'Что вы хотели получить в результате?',
     'Сформулируйте цель и объясните, как поймёте, что достигли её.'),
    ('process', 'Ход работы', 'Как работала команда и что сделал каждый участник?',
     'Выделите главные шаги, вклад участников и одно важное решение команды.'),
    ('outcome', 'Результат', 'Что получилось и как вы это проверили?',
     'Приведите пример, измерение или демонстрацию результата.'),
    ('conclusion', 'Выводы', 'Чему вы научились и что улучшили бы дальше?',
     'Назовите вывод, ограничение работы и возможный следующий шаг.'),
)
MAX_POINT = 1200


def initialize_preparation(conn):
    execute_schema(conn, """CREATE TABLE IF NOT EXISTS project_defense_plans (
        project_id INTEGER PRIMARY KEY REFERENCES projects(id),
        problem TEXT NOT NULL DEFAULT '',
        goal TEXT NOT NULL DEFAULT '',
        process TEXT NOT NULL DEFAULT '',
        outcome TEXT NOT NULL DEFAULT '',
        conclusion TEXT NOT NULL DEFAULT '',
        updated_by INTEGER REFERENCES users(id),
        revision INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL DEFAULT (CAST(CURRENT_TIMESTAMP AS TEXT))
    )""")


def plan_for(conn, project_id):
    row = conn.execute('''SELECT p.*,u.username AS author_name FROM project_defense_plans p
        LEFT JOIN users u ON u.id=p.updated_by WHERE p.project_id=?''', (project_id,)).fetchone()
    if row:
        return dict(row)
    return dict(project_id=project_id, revision=0, updated_at='', author_name=None,
                **{name: '' for name, *_ in POINTS})


def save_plan(conn, project_id, user, form):
    begin_project_write(conn, project_id)
    try:
        if user['role'] != 'student' or not participant(conn, project_id, user['id']):
            raise ValueError('Сохранять план могут только ученики — участники проекта.')
        current = plan_for(conn, project_id)
        if form.get('revision') != str(current['revision']):
            raise ValueError('План уже изменён другим участником. Ваши тезисы сохранены на экране; сравните их с актуальным планом.')
        if form.get('action') != 'save':
            raise ValueError('Выберите сохранение плана.')
        values = [form.get(name, '').strip() for name, *_ in POINTS]
        if any(len(value) > MAX_POINT for value in values):
            raise ValueError(f'Каждый тезис — не длиннее {MAX_POINT} символов.')
        conn.execute('''INSERT INTO project_defense_plans
            (project_id,problem,goal,process,outcome,conclusion,updated_by,revision)
            VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(project_id) DO UPDATE SET
            problem=excluded.problem,goal=excluded.goal,process=excluded.process,
            outcome=excluded.outcome,conclusion=excluded.conclusion,updated_by=excluded.updated_by,
            revision=excluded.revision,updated_at=CAST(CURRENT_TIMESTAMP AS TEXT)''',
            (project_id, *values, user['id'], current['revision'] + 1))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def material_url(value):
    """Never fetch external URLs; reject unsafe legacy links in this view too."""
    return value if safe_web_url(value) else ''


def render_finish(conn, project_id, user, stages, defense):
    """The three decisions are independent. Never read a teammate's private grade."""
    base = f'/project/{project_id}'
    student = user['role'] == 'student'
    done, current = stage_summary(stages)
    published = []
    if student:
        rows = conn.execute("""SELECT a.scores_json, u.username FROM project_assessments a
            JOIN users u ON u.id=a.teacher_id WHERE a.project_id=? AND a.student_id=? AND a.state='published'
            ORDER BY a.updated_at DESC, a.teacher_id""", (project_id, user['id']))
        for row in rows:
            total, grade = summarize(load_scores(row))
            published.append(f'<p>{escape(row["username"])} · {total} / {MAX_SCORE} · Оценка {grade}</p>')
        grade_text = ''.join(published) or '<p>Оценка ещё не опубликована</p>'
    else:
        grade_text = '<p>Личные оценки участников</p>'
    saved = conn.execute('SELECT id,version FROM project_passports WHERE project_id=? ORDER BY version DESC LIMIT 1',
                         (project_id,)).fetchone()
    passport = f'{base}/passport' + (f'/{saved["id"]}' if saved else '')
    version = f'Версия {saved["version"]}' if saved else 'Текущие материалы проекта'
    state = defense['state']
    if student and current:
        primary = (stage_editor_url(project_id, current['number']), f'Открыть этап {current["number"]}')
    elif student and state == 'returned':
        primary = (base + '/defense', 'Исправить видеозащиту')
    elif student and state == 'draft':
        primary = (base + '/preparation', 'Подготовить выступление')
    elif state == 'submitted':
        primary = ((base + '/defense', 'Открыть запись') if student else
                   (center_url(work=f'defense-{project_id}', detail=True), 'Проверить видеозащиту'))
    elif not student and current and current['state'] == 'review':
        primary = (center_url(work=f'stage-{project_id}-{current["number"]}', detail=True), 'Проверить этап')
    elif state == 'accepted' and (not student or published):
        primary = (base + '/assessment', 'Посмотреть свои оценки' if student else 'Перейти к оцениванию')
    else:
        primary = (passport, 'Открыть паспорт')
    title = ('Проект завершён' if done == 5 and state == 'accepted' and published else 'Защита и результат')
    return f'''<section class="finish-summary" aria-labelledby="outcome-title">
        <header><h2 id="outcome-title">{title}</h2><a class="btn" href="{escape(primary[0], quote=True)}">{primary[1]} {icon('arrow')}</a></header>
        <div class="finish-facts">
          <a href="{base}/stages">{icon('stages')}<div><h3>Этапы</h3><p>Принято {done} из 5</p></div></a>
          <a href="{base}/defense">{icon('video')}<div><h3>Видеозащита</h3><p>{DEFENSE_STATES[state] if defense['revision'] else "Записи пока нет"}</p></div></a>
          <a href="{base}/assessment">{icon('assessment')}<div><h3>{"Моя оценка" if student else "Оценивание"}</h3>{grade_text}</div></a>
        </div>
        <a class="finish-passport" href="{passport}">{icon('document')}<div><h3>Паспорт проекта</h3><p>{version}</p></div>{icon('arrow')}</a>
    </section>'''


def render_preparation(project_id, user, plan, stages, defense, token, form=None):
    base = f'/project/{project_id}'
    student = user['role'] == 'student'
    values = form if form is not None else plan
    stale = form is not None and form.get('revision') != str(plan['revision'])
    filled = sum(bool(plan[name].strip()) for name, *_ in POINTS)
    metadata = (f'Сохранено: {format_timestamp(plan["updated_at"])} · {escape(plan["author_name"] or "участник проекта")}'
                if plan['revision'] else 'План пока не сохранён')
    fields = ''
    for number, (name, title, prompt, hint) in enumerate(POINTS, 1):
        content = (f'<label for="prep-{name}">{escape(prompt)}</label>'
                   f'<p class="prep-hint" id="prep-{name}-hint">{escape(hint)} До {MAX_POINT} символов.</p>'
                   f'<textarea id="prep-{name}" name="{name}" rows="3" maxlength="{MAX_POINT}" '
                   f'aria-describedby="prep-{name}-hint">{escape(values.get(name, ""))}</textarea>'
                   if student else
                   f'<p class="prep-note{" empty" if not plan[name].strip() else ""}">{escape(plan[name]) if plan[name].strip() else "Тезис пока не добавлен."}</p>')
        fields += (f'<section class="prep-point" aria-labelledby="prep-{name}-title">'
                   f'<div class="prep-point-heading"><span aria-hidden="true">{number:02}</span>'
                   f'<h3 id="prep-{name}-title">{title}</h3></div>{content}</section>')
    if student:
        conflict = ''
        if stale:
            current = ''.join(f'<h4>{title}</h4><p class="prep-note">{escape(plan[name]) or "Не заполнено"}</p>'
                              for name, title, *_ in POINTS)
            conflict = (f'<details class="prep-conflict"><summary>Актуальный сохранённый план</summary>{current}</details>'
                        f'<p><a class="action-link" href="{base}/preparation" target="_blank" rel="noopener noreferrer">'
                        f'Открыть актуальный план в новой вкладке {icon("external")}</a></p>')
        fields = (f'<form method="post" class="prep-form" data-guard-draft data-draft-unsaved="{int(form is not None)}">{hidden_token(token)}'
                  f'<input type="hidden" name="revision" value="{escape(str(values.get("revision", plan["revision"])), quote=True)}">'
                  + fields + f'<div class="prep-save"><button name="action" value="save" data-ui-icon="save"'
                  + (' disabled' if stale else '') + '>Сохранить план</button>'
                  '<p>Общий план команды. Сохраните тезисы перед уходом со страницы.</p></div></form>' + conflict)

    practice = '''<div class="practice-bar"><button type="button" class="secondary" data-practice-start hidden>Репетиция с таймером</button>
        <span data-practice-duration role="status"></span></div>
        <dialog id="practice" aria-labelledby="practice-heading"><div class="practice-bar"><time>00:00</time>
        <form method="dialog"><button class="secondary">Закрыть</button></form></div>
        <div aria-live="polite"><h2 id="practice-heading"></h2><p data-text tabindex="0"></p></div>
        <div class="practice-actions"><button data-prev class="secondary">Назад</button>
        <button data-pause class="secondary">Пауза</button><button data-next>Дальше</button></div></dialog>
        <script src="/static/rehearsal.js?v=1" defer></script>''' if student else ''
    final = stages[4]
    presentation = material_url(final['presentation_url'])
    video = material_url(defense['video_url'])
    description = final['result'].strip()
    materials = (
        ('Описание проекта', bool(description), 'Из результата пятого этапа',
         f'{base}/stages#stage-5-result', '', description[:160] + ('…' if len(description) > 160 else '')),
        ('Презентация', bool(presentation), 'Ссылка из пятого этапа',
         f'{base}/stages#stage-5-result', presentation, ''),
        ('Запись защиты', bool(video), 'Ссылка из раздела видеозащиты',
         f'{base}/defense', video, ''),
    )
    ready = sum(item[1] for item in materials)
    cards = ''
    for title, present, source, edit_url, url, excerpt in materials:
        action = ('Посмотреть' if present else 'Добавить') if student else 'Посмотреть'
        open_link = (f'<a aria-label="Открыть: {title}" href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">'
                     f'Открыть {icon("external")}</a>' if url else '')
        cards += (f'<li class="prep-material{" added" if present else ""}">'
                  f'<div class="prep-material-title">{icon("check" if present else "folder")}<h3>{title}</h3></div>'
                  f'<span class="prep-material-state">{"Добавлено" if present else "Не добавлено"}</span>'
                  f'<p>{source}</p>' + (f'<p class="prep-excerpt">{escape(excerpt)}</p>' if excerpt else '')
                  + f'<div class="prep-material-actions">{open_link}<a aria-label="{title}: {action.lower()} в проекте" href="{edit_url}">{action} в проекте {icon("arrow")}</a></div></li>')
    reviews = ''
    for label, state, comment, previous, url in (
        ('Документация', stage_label(final, next((s['number'] for s in stages if s['state'] != 'done'), None)), final['teacher_comment'], final['state'] == 'review', f'{base}/stages#stage-5-result'),
        ('Видеозащита', DEFENSE_STATES[defense['state']], defense['teacher_comment'], defense['state'] == 'submitted', f'{base}/defense'),
    ):
        reviews += (f'<div class="prep-review"><div><strong>{label}</strong><span>{escape(state)}</span></div>'
                    + (f'<p class="prep-note"><b>{"Замечание к предыдущей сдаче" if previous else "Комментарий учителя"}:</b> {escape(comment)}</p>' if comment else '')
                    + f'<a href="{url}">{"Открыть проверку" if not student else "Открыть работу"} {icon("arrow")}</a></div>')
    return f'''<link rel="stylesheet" href="/static/defense-preparation.css?v=20261027">
        <div class="prep-intro">
        <span>План доступен команде и руководителю</span>
        <nav class="prep-jump" aria-label="На этой странице"><a href="#prep-plan-title">План выступления</a><a href="#prep-materials-title">Материалы · {ready}/3</a></nav></div>
        <div class="prep-layout"><section class="prep-plan" aria-labelledby="prep-plan-title">
            <header class="prep-section-heading"><div><span class="prep-eyebrow">Выступление</span><h2 id="prep-plan-title">План выступления</h2></div>
            <span class="prep-counter">Сохранено {filled} из 5 тезисов</span></header>
            <p class="prep-meta">{metadata}</p>
            {practice}
            {fields}</section>
        <aside class="prep-sidebar" aria-label="Материалы и проверка">
            <section class="prep-materials" aria-labelledby="prep-materials-title">
                <span class="prep-eyebrow">Готовность материалов</span><h2 id="prep-materials-title">Что уже собрано</h2>
                <p class="prep-count"><strong>{ready}<span> / 3</span></strong><span>материалов добавлено</span></p>
                <ul>{cards}</ul><p class="prep-footnote">Проверьте доступ учителя по ссылкам.</p>
            </section>
            <section class="prep-reviews" aria-labelledby="prep-reviews-title"><h2 id="prep-reviews-title">Решения учителя</h2>{reviews}
                <a class="action-link" href="{base}/history">История работ и решений {icon('history')}</a>
            </section>
            <a class="prep-defense-link" href="{base}/defense">{icon('video')} Перейти к видеозащите {icon('arrow')}</a>
        </aside></div>'''
