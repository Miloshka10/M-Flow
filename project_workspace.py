"""Read-only project overview. Presentation never grants mutation permissions."""
from interface import icon
from deadlines import business_today, deadline_info, deadline_text, format_timestamp, task_sort_key
from html import escape

from grading import MAX_SCORE, load_scores, summarize
from project_stages import stage_summary, stage_label, stage_needs_revision, STAGE_DESCRIPTIONS
from video_defense import DEFENSE_STATES
from navigation import project_navigation, project_step_url, stage_editor_url
from design_suite import initials


def task_deadline(tasks, today=None):
    today = today or business_today()
    deadlines = []
    for task in tasks:
        info = deadline_info(task['deadline'], task['status'], today)
        if info['active']:
            deadlines.append(info)
    if not deadlines:
        return 'Нет незавершённых задач со сроком'
    return deadline_text(min(deadlines, key=lambda info: info['date']))


def next_step(stages, role, owner, has_teacher, defense, has_published=False):
    """Actions are links to existing forms, not duplicate POST workflows."""
    _, current = stage_summary(stages)
    def step(key, title, text, target=None, action=None):
        return dict(key=key, title=title, text=text, target=target, action=action)
    if role == 'student' and not has_teacher and (current is not None or defense['state'] != 'accepted' or not has_published):
        editable = bool(current and current['state'] in ('todo', 'progress'))
        return step('teacher-missing', 'В проекте пока нет учителя',
                    'Прими приглашение. После подтверждения учителя можно отправить работу.' if owner else
                    ('Попроси владельца проекта подключить учителя. Пока можно сохранить черновик.' if editable else
                     'Попроси владельца согласовать подключение руководителя. Отправленный результат нельзя менять до решения учителя.' if current else
                     'Попроси владельца согласовать подключение руководителя для продолжения проверки защиты и оценивания.'),
                    '/supervision' if owner else (f'stages#stage-{current["number"]}-result' if editable else None),
                    'Принять приглашение' if owner else ('Подготовить черновик' if editable else None))
    if role == 'teacher':
        if current and current['state'] == 'review':
            return step('review', 'Результат ждёт проверки', 'Откройте отправленную работу.',
                        f'stages#stage-{current["number"]}-result', 'Проверить этап')
        if defense['state'] == 'submitted':
            return step('defense-review', 'Видеозащита ждёт проверки', 'Откройте запись выступления и сохраните решение по защите.', 'defense', 'Проверить видеозащиту')
        if current:
            if stage_needs_revision(current):
                return step('await-revision', 'Ожидается исправленный результат', 'Решение можно принять после повторной сдачи.',
                            f'stages#stage-{current["number"]}-result', 'Посмотреть замечание')
            return step('await-result', 'Ученики готовят результат', 'Проверка откроется после сдачи этапа.',
                        '#task-board', 'Посмотреть задачи и отчёты')
        return step('stages-accepted', 'Все пять этапов приняты',
                    'Видеозащита принята. Проверьте опубликованные оценки участников.' if defense['state'] == 'accepted' else
                    'Приём этапов не заменяет защиту и оценивание. Запись пока не отправлена или ожидается её доработка.',
                    'assessment' if defense['state'] == 'accepted' else 'defense',
                    'Перейти к оцениванию' if defense['state'] == 'accepted' else 'Посмотреть видеозащиту')
    if current:
        target = f'stages#stage-{current["number"]}-result'
        if current['state'] == 'review':
            return step('await-review', 'Результат у учителя', 'Редактирование откроется, если учитель вернёт работу.', '#task-board', 'Перейти к задачам')
        if stage_needs_revision(current):
            return step('revise', 'Доработай результат этапа', 'Исправь работу по замечанию и отправь снова.', target, 'Перейти к доработке')
        if current['result'].strip() and (current['number'] != 5 or current['presentation_url']):
            return step('ready', 'Черновик готов к отправке', 'Проверь текст и отправь учителю.', target, 'Перейти к отправке')
        if current['state'] == 'todo':
            return step('start', 'Согласуй тему с учителем' if current['number'] == 1 else 'Начни следующий этап', STAGE_DESCRIPTIONS[current['number']], target, 'Подготовить результат')
        return step('work', 'Продолжи работу над этапом', STAGE_DESCRIPTIONS[current['number']], target, 'Дополнить результат')
    if defense['state'] in ('draft', 'returned'):
        return step('defense-prepare', 'Этапы приняты — подготовь видеозащиту' if defense['state'] == 'draft' else 'Исправь запись защиты',
                    'Добавь ссылку на запись и открой учителю доступ.' if defense['state'] == 'draft' else
                    'Открой видеозащиту, прочитай замечание учителя и отправь исправленную запись.', 'defense', 'Подготовить видеозащиту' if defense['state'] == 'draft' else 'Доработать видеозащиту')
    if defense['state'] == 'submitted':
        return step('defense-wait', 'Этапы приняты, защита на проверке', 'Запись ожидает решения учителя. Принятые этапы не означают, что защита и оценивание завершены.', 'defense', 'Посмотреть состояние защиты')
    return step('assessment', 'Этапы и видеозащита приняты', 'Твои опубликованные баллы доступны в оценивании.' if has_published else
                'Опубликованной оценки пока нет.', 'assessment', 'Посмотреть свои оценки')


def render_team_map(project_id, name, members, tasks, today):
    students = [member for member in members if member['role'] == 'student']
    if len(students) < 2:
        return ''
    active = sorted((task for task in tasks if task['status'] != 'done' and task['assignee_id'] is not None),
                    key=lambda task: (task_sort_key(task, 'deadline')[:2], task['status'] != 'progress',
                                      task_sort_key(task)))
    next_task = {}
    for task in active:
        next_task.setdefault(task['assignee_id'], task)
    nodes = []
    for student in students:
        task = next_task.get(student['id'])
        content = '<p>Нет открытых задач</p>'
        if task:
            deadline = deadline_info(task['deadline'], task['status'], today)
            when = (f'<small class="{deadline["css"]}">{escape(deadline_text(deadline))}</small>'
                    if deadline['active'] else '')
            content = f'''<a href="/project/{project_id}#task-{task['id']}">{escape(task['title'])} {icon('arrow')}</a>{when}'''
        username = student['username']
        nodes.append(f'''<li><details name="project-team-member"><summary>
            <span class="project-team-initials" aria-hidden="true">{escape(initials(username))}</span>
            <strong>{escape(username)}</strong></summary>
            <div class="project-team-task">{content}</div></details></li>''')
    return f'''<section class="project-team-map" aria-labelledby="project-team-map-title">
        <h2 id="project-team-map-title">Команда проекта</h2>
        <div class="project-team-hub">{icon('folder')} <strong>{escape(name)}</strong></div>
        <ul class="project-team-nodes">{''.join(nodes)}</ul></section>'''


def render_workspace(project_id, name, user, owner, members, stages, defense, assessments, tasks,
                     completed_tasks, progress, overdue, today=None, active='overview', criteria_html=''):
    done, current = stage_summary(stages)
    has_teacher = any(member['role'] == 'teacher' for member in members)
    step = next_step(stages, user['role'], owner, has_teacher, defense, bool(assessments))
    base = f'/project/{project_id}'
    action_url = project_step_url(project_id, step)
    action = f'<a class="btn" href="{action_url}">{step["action"]} {icon('arrow')}</a>' if action_url else ''
    member_list = ''.join(f'<li>{escape(m["username"])} <span>{"Учитель" if m["role"] == "teacher" else "Ученик"}</span></li>' for m in members)
    names = ', '.join(m['username'] for m in members[:3]) + (' и другие' if len(members) > 3 else '')
    current_name = f'Этап {current["number"]} / {escape(current["title"])}' if current else 'Все пять этапов приняты'
    current_label = stage_label(current) if current else 'Этапы приняты'
    feedback = ''
    if current and stage_needs_revision(current):
        reviewer = escape(current.get('reviewer_name') or 'Учитель проекта')
        updated = f' · Последнее обновление этапа: {format_timestamp(current["updated_at"])}' if current['updated_at'] else ''
        feedback = f'''<aside class="journey-feedback" data-feedback-state="returned" aria-label="Замечание учителя"><strong>Что исправить · этап {current['number']}</strong>
            <small>{reviewer}{updated}</small><p tabindex="0" aria-label="Замечание учителя; длинный текст можно прокрутить">{escape(current['teacher_comment'] or 'Комментарий не указан. Уточните, что нужно исправить, у учителя проекта.')}</p>
            </aside>'''
    else:
        accepted = next((stage for stage in reversed(stages) if stage['state'] == 'done'), None)
        if accepted:
            comment = accepted['teacher_comment'] or 'Принято без комментария. Следующий доступный шаг указан выше.'
            feedback += f'''<aside class="journey-feedback" aria-label="Принятый этап"><strong>Этап {accepted['number']} принят учителем</strong>
                <p tabindex="0">{escape(comment)}</p><a href="{base}/stages#stage-{accepted['number']}-result">Посмотреть принятое решение {icon('arrow')}</a></aside>'''
    if defense['state'] in ('returned', 'accepted'):
        comment = defense['teacher_comment'] or 'Комментарий не указан. При необходимости уточните решение у учителя проекта.'
        returned = defense['state'] == 'returned'
        feedback += f'''<aside class="journey-feedback" aria-label="Решение по видеозащите"><strong>{'Что исправить · видеозащита' if returned else 'Видеозащита принята учителем'}</strong>
            <p tabindex="0">{escape(comment)}</p><a href="{base}/defense{'#defense-edit' if returned and user['role'] == 'student' else ''}">{'Перейти к доработке записи' if returned and user['role'] == 'student' else 'Посмотреть решение по защите'} {icon('arrow')}</a></aside>'''
    route = ''
    for stage in stages:
        locked = bool(current and stage['number'] > current['number'])
        label = stage_label(stage, current['number'] if current else None)
        title = escape(stage['title'])
        stage_href = (stage_editor_url(project_id, stage['number']) if user['role'] == 'student'
                      else action_url if step['key'] == 'review' and stage == current
                      else f'{base}/stages#stage-{stage["number"]}')
        title_html = title if locked else f'<a href="{stage_href}">{title}</a>'
        explanation = f'Откроется после принятия этапа {stage["number"] - 1} учителем.' if locked else STAGE_DESCRIPTIONS[stage['number']]
        css = 'locked' if locked else 'accepted' if stage['state'] == 'done' else 'current'
        marker = icon('check') if css == 'accepted' else str(stage['number'])
        route += f'''<li class="route-stage {css}" {'aria-current="step"' if css == 'current' else ''}>
            <span class="route-marker" aria-hidden="true">{marker}</span><div><strong>{title_html}</strong>
            <span class="route-state">{label}</span><p>{explanation}</p></div></li>'''
    if user['role'] == 'teacher':
        grading = f'Опубликовано ваших оценок: {len(assessments)}' if assessments else 'Ваших опубликованных оценок пока нет'
    else:
        grades = []
        for row in assessments:
            try:
                scores = load_scores(row)
                if not isinstance(scores, dict):
                    raise ValueError('Invalid stored score structure')
                total, grade = summarize(scores)
                grades.append(f'{total} / {MAX_SCORE} · оценка {grade if grade is not None else "не определена"} · {escape(row["teacher_name"])}')
            except (ValueError, TypeError):
                grades.append('Оценка опубликована · подробности в разделе оценивания')
        grading = '<br>'.join(grades) or 'Ваша оценка ещё не опубликована'
    team_map = render_team_map(project_id, name, members, tasks, today or business_today())
    defense_label = DEFENSE_STATES[defense['state']] if defense['revision'] else 'Запись ещё не добавлена'
    return f'''<div class="journey-heading"><div><h1>{escape(name)}</h1>
            <details class="journey-members"><summary>Участники: {len(members)} · {escape(names) or 'Команда пока не сформирована'}</summary><ul>{member_list}</ul></details></div>
            <a class="action-link" href="/next/project/{project_id}">{icon('overview')} {"Редактор проекта" if user["role"] == "student" else "Обзор проекта"}</a></div>
        {project_navigation(project_id, active)}<section class="project-overview" aria-label="Маршрут проекта">
        <div class="ui-project-overview-grid"><section class="ui-project-next" aria-label="Следующий шаг проекта">
            <div class="journey-action" data-next-step="{step['key']}"><span class="eyebrow">СЛЕДУЮЩИЙ ШАГ</span>
            <p>{current_name + " · " + current_label if current else "5 из 5 этапов"}</p><h2>{step['title']}</h2><p>{step['text']}</p>{action}</div>
            {feedback}
            <p class="ui-project-deadline"><span data-task-deadline>{task_deadline(tasks, today)}</span></p></section>
        <aside class="ui-project-aside"><section class="ui-project-progress" aria-label="Прогресс проекта"><span class="eyebrow">ПРИНЯТЫЕ ЭТАПЫ</span>
            <div class="ui-progress-number">{done:02d} <small>/ 05</small></div><p>Принято {done} из 5 этапов</p>
            <div class="project-progress" aria-hidden="true"><div style="width:{done * 20}%"></div></div>
            <details class="work-task-progress"><summary>Задачи команды</summary><div class="ui-task-summary"><span>Прогресс задач</span><strong data-project-progress>{progress}%</strong></div>
            <p data-project-progress-text>{completed_tasks} из {len(tasks)} задач выполнено</p>
            <div class="project-progress" aria-hidden="true"><div data-project-progress-fill style="width:{progress}%"></div></div></details></section>
        <section class="project-supervisor" aria-labelledby="supervisor-title"><h2 id="supervisor-title">Руководитель проекта</h2>
            <p>{escape(', '.join(m['username'] for m in members if m['role'] == 'teacher')) if has_teacher else 'Учитель пока не подключён. Черновики можно готовить уже сейчас.'}</p>
            <a class="action-link" href="/supervision?project={project_id}">Подключение и согласования {icon('arrow')}</a></section></aside></div>
        {criteria_html}{team_map}<details class="journey-route"><summary data-ui-icon="stages">Маршрут из пяти этапов <span>Принято {done} / 5</span></summary>
            <p class="journey-explanation">Задачи помогают выполнять работу. Этап принимается только после решения учителя; защита и оценки проверяются отдельно.</p><ol>{route}</ol></details>
        <section class="project-finish" aria-labelledby="finish-title"><h2 id="finish-title">Завершение проекта</h2>
            <p>Подготовьте выступление, отправьте видеозащиту и посмотрите итоговую оценку. Открыть эти разделы можно в любое время.</p>
            <div class="project-finish-links"><a href="{base}/preparation"><strong>{icon('tasks')} Подготовка к защите</strong><span>Материалы и план выступления</span></a>
            <a href="{base}/defense"><strong>{icon('video')} Видеозащита</strong><span>{defense_label}</span></a>
            <a href="{base}/assessment"><strong>{icon('assessment')} Оценивание</strong><span>{grading}</span></a></div></section>
    </section>'''
