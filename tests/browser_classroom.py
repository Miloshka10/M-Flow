"""Browser smoke for the two classroom roles, on a synthetic loopback SQLite."""
from contextlib import closing, contextmanager
from datetime import date, timedelta
import os
from pathlib import Path
import re
import sys
import tempfile
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server
from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@contextmanager
def classroom_server():
    with tempfile.TemporaryDirectory(prefix='mflow-browser-') as directory, patch.dict(os.environ, {
        'M_FLOW_DATABASE_BACKEND': 'sqlite',
        'M_FLOW_DATABASE': str(Path(directory) / 'browser.db'),
        'M_FLOW_SECRET_KEY': 'local-browser-smoke-only',
        'M_FLOW_DEBUG': '0',
        'M_FLOW_TEACHER_USER': '',
        'M_FLOW_TEACHER_PASSWORD': '',
    }):
        if os.environ.get('M_FLOW_TEST_OLLAMA') != '1':
            os.environ.update(M_FLOW_OLLAMA_MODEL='browser-test', M_FLOW_REVIEW_PROVIDER='ollama')
        import app
        app.app.config.update(SESSION_COOKIE_SECURE=False, TEACHER_REGISTRATION_CODE='browser-only-registration-code')
        with closing(app.get_db()) as conn:
            password = generate_password_hash('browser-smoke-password')
            conn.executemany('INSERT INTO users(username,password,role) VALUES(?,?,?)', [
                ('outside-smoke', password, 'teacher'),
            ])
            conn.commit()
        server = make_server('127.0.0.1', 0, app.app, threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()
            server.server_close()


def login(page, url, username):
    page.goto(url)
    page.get_by_label('Логин', exact=True).fill(username)
    page.get_by_label('Пароль', exact=True).fill('browser-smoke-password')
    page.get_by_label('Пароль', exact=True).press('Enter')
    page.wait_for_url(url.removesuffix('/login') + ('' if urlsplit(url).path.startswith('/teacher') else '/'))


def submit_stage(page, result, presentation=False, *, revision=False):
    page.locator('textarea[name="result"]').fill(result)
    if presentation:
        page.get_by_label('Ссылка на презентацию').fill('https://example.com/slides')
    page.get_by_role('button', name='Отправить исправления' if revision else 'Отправить учителю').click()
    expect(page.get_by_text('Этап отправлен учителю на проверку.', exact=True)).to_be_visible()


def rich_test_uploads():
    from test_rich_attachment_text import scanned_work, text_pdf, workbook

    return [
        {'name': 'report.pdf', 'mimeType': 'application/pdf',
         'buffer': text_pdf('Sensor A: 20.1, 20.2, 20.3 Celsius.')},
        {'name': 'measurements.xlsx', 'mimeType': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
         'buffer': workbook('<row><c r="A1" t="inlineStr"><is><t>Датчик Б</t></is></c>'
                            '<c r="B1"><v>23.4</v></c><c r="C1"><v>24.7</v></c><c r="D1"><v>25.1</v></c></row>')},
        {'name': 'scan.png', 'mimeType': 'image/png', 'buffer': scanned_work('PNG')},
    ]


def exercise_project_studio(student, teacher, base, project_path):
    editor = base + '/next' + project_path
    title = 'Уточнить место измерений'
    student.goto(editor)
    student.locator('[data-tab=tasks]').click()
    expect(student.locator('[data-task-count]')).to_be_visible()
    student.locator('[data-create-task]').click()
    drawer = student.locator('#drawer-task-create')
    expect(drawer).to_be_visible()
    expect(drawer.locator('select[name=stage_number]')).to_have_value('1')
    drawer.locator('[name=title]').fill(title)
    drawer.locator('select[name=assignee_id]').select_option(label='student-smoke')
    drawer.get_by_role('button', name='Добавить', exact=True).click()
    expect(student.locator('.desk-task:visible')).to_contain_text(title)
    assert student.url.startswith(editor)
    student.locator('[data-saved-task]').click()
    expect(drawer.locator('h2')).to_have_text(title)
    drawer.locator('[data-close-task]').click()
    student.locator('[data-view=board]').click()
    expect(student.locator('[data-lane=todo] .desk-task')).to_be_visible()
    late = student.context.new_page()
    late.goto(student.url)
    expect(late.locator('[data-lane=todo] .desk-task')).to_be_visible()
    student.locator('.desk-task:visible select').select_option('progress')
    expect(student.locator('[data-lane=progress] .desk-task')).to_be_visible()
    late.locator('.desk-task:visible select').select_option('done')
    expect(late.locator('[data-task-message]')).to_contain_text('уже изменился')
    late.locator('[data-task-refresh]').click()
    expect(late.locator('[data-lane=progress] .desk-task')).to_be_visible()
    late.close()
    student.locator('[data-task-undo]').click()
    expect(student.locator('[data-lane=todo] .desk-task')).to_be_visible()
    desktop = student.context.browser.new_context(
        viewport={'width': 1366, 'height': 850}, storage_state=student.context.storage_state())
    try:
        board = desktop.new_page()
        board.goto(student.url)
        board.locator('[data-lane=todo] .desk-task').drag_to(board.locator('[data-lane=progress]'))
        expect(board.locator('[data-lane=progress] .desk-task')).to_be_visible()
        board.locator('[data-task-undo]').click()
        expect(board.locator('[data-lane=todo] .desk-task')).to_be_visible()
    finally:
        desktop.close()
    student.locator('.desk-task:visible strong').click()
    drawer.locator('[data-edit-task]').click()
    drawer.locator('textarea').fill('Проверить место без прямого солнца')
    drawer.locator('select[name=priority]').select_option('high')
    drawer.get_by_role('button', name='Сохранить', exact=True).click()
    expect(student.locator('.desk-task:visible em')).to_have_text('Высокий')
    student.locator('[data-settings]').click()
    student.locator('[data-priority]:is(select)').select_option('high')
    student.reload()
    expect(student.locator('[data-clear=priority]')).to_contain_text('Высокий')
    expect(student.locator('[data-view=board]')).to_have_attribute('aria-pressed','true')
    student.goto(editor)
    student.locator('[data-stage-tasks]:visible').click()
    expect(student.get_by_label('Область поиска задач')).to_have_value('stage')
    student.locator('[data-task-filter=mine]').click()
    expect(student.locator('.desk-task:visible')).to_contain_text(title)
    student.locator('[data-task-filter=done]').click()
    student.locator('[data-clear-tasks]').click()
    search = student.get_by_label('Поиск по задаче или исполнителю')
    search.fill('Нет совпадения')
    expect(student.locator('[data-clear-tasks]')).to_be_visible()
    search.fill('ИЗМЕРЕНИЙ')
    student.locator('.desk-task:visible').click()
    expect(student.locator('dialog[open] h2').first).to_have_text(title)
    expect(student.locator('[data-description]')).to_contain_text('без прямого солнца')
    student.locator('[data-task-source]').click()
    expect(student.locator('.task-card').filter(has_text=title).first).to_be_attached()
    expect(student.locator('dialog[open] h2').first).to_have_text(title)
    student.goto(base + '/')
    expect(student.locator('#my-projects')).to_be_hidden()
    expect(student.locator('.day-project-tasks')).to_be_visible()
    student.locator('.week-heading a').click()
    student.locator('.plan-periods a[href*="when=undated"]').click()
    student.get_by_role('searchbox', name='Задача или проект').fill('измерений')
    student.get_by_label('Только мои').check()
    student.get_by_role('button', name='Найти', exact=True).click()
    student.wait_for_url('**/plan?**mine=1**')
    expect(student.locator('.plan-row')).to_contain_text(title)
    student.locator('.plan-filters summary').click()
    student.locator('.plan-filters select[name=project]').select_option(project_path.rsplit('/', 1)[-1])
    student.get_by_role('button', name='Найти', exact=True).click()
    student.wait_for_url('**/plan?**project=**')
    student.locator('.plan-update button[value=progress]').click()
    expect(student.locator('.plan-notice')).to_contain_text('Задача в работе')
    student.locator('.plan-update button[value=done]').click()
    expect(student.locator('.plan-notice')).to_contain_text('Задача выполнена')
    expect(student.locator('.plan-row')).to_have_count(0)
    student.locator('.plan-notice button').click()
    expect(student.locator('.plan-row')).to_contain_text('В работе')
    expect(student.get_by_role('searchbox')).to_have_value('измерений')
    expect(student.get_by_label('Только мои')).to_be_checked()
    student.locator('.plan-row').click()
    expect(student.locator('dialog[open] h2').first).to_have_text(title)
    teacher.goto(base + project_path + '/team')
    teacher.locator('.roster-progress').click()
    expect(teacher.locator('[data-person-filter]')).to_contain_text('student-smoke')
    expect(teacher.locator('[data-create-task]')).to_have_count(0)
    expect(teacher.locator('.desk-task:visible')).to_contain_text(title)
    expect(teacher.locator('.desk-task select')).to_have_count(0)
    teacher.locator('.desk-task strong').click()
    expect(teacher.locator('[data-description]')).to_contain_text('без прямого солнца')
    expect(teacher.locator('[data-edit-task]')).to_have_count(0)
    teacher.locator('[data-close-task]').click()
    teacher.locator('[data-person-filter]').click()
    expect(teacher.locator('[data-person-filter]')).to_be_hidden()
    print('PASS: stage task, mobile search, filters, task drawer and teacher roster.')


def exercise(browser, base):
    real_analysis = os.environ.get('M_FLOW_TEST_OLLAMA') == '1'
    criterion = 'В PDF приведены три показания датчика A'
    teacher = browser.new_page()
    student = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True).new_page()
    outsider = browser.new_page()
    page_errors = []
    for page in (teacher, student, outsider):
        page.set_default_timeout(8000)
        page.on('pageerror', lambda error: page_errors.append(str(error)))
    # Registration itself is part of the end-to-end rehearsal.
    for role, username, landing in [('teacher', 'teacher-smoke', '/teacher'), ('student', 'student-smoke', '/')]:
        signup = browser.new_page(viewport={'width': 390, 'height': 844})
        signup.goto(base + ('/teacher/register' if role == 'teacher' else '/register'))
        if role == 'teacher':
            signup.locator('#auth-teacher-code').fill('browser-only-registration-code')
        signup.locator('#auth-username').fill(username)
        signup.locator('#auth-password').fill('browser-smoke-password')
        signup.locator('#auth-repeat-password').fill('browser-smoke-password')
        signup.get_by_role('button', name='Создать аккаунт').click()
        signup.wait_for_url(base + landing, timeout=8000)
        signup.close()
    print('PASS: new teacher and student registered through the public forms.')
    teacher.goto(base + '/teacher/login')
    teacher.get_by_role('link', name='Забыли пароль?').click()
    expect(teacher.locator('#account-entry .cableway')).to_be_visible()
    expect(teacher.locator('#account-entry .brand')).to_have_attribute('href', '/teacher/login')
    teacher.goto(base + '/login')
    expect(teacher.locator('.scene-toggle')).to_have_count(0)
    teacher.emulate_media(reduced_motion='reduce')
    teacher.wait_for_function("document.querySelector('.near-car').getAnimations().length === 0")
    teacher.emulate_media(reduced_motion='no-preference')
    teacher.wait_for_function("document.querySelector('.near-car').getAnimations().some(a => a.playState === 'running')")
    teacher.get_by_role('link', name='Зарегистрироваться', exact=True).click()
    teacher.wait_for_url(base + '/register')
    expect(teacher.locator('.cableway')).to_be_visible()
    expect(teacher.locator('#auth-repeat-password')).to_be_visible()
    teacher.get_by_role('link', name='Войти', exact=True).click()
    teacher.wait_for_url(base + '/login')
    teacher.get_by_label('Логин', exact=True).fill('teacher-smoke')
    teacher.get_by_label('Пароль', exact=True).fill('browser-smoke-password')
    teacher.get_by_label('Пароль', exact=True).press('Enter')
    teacher.get_by_role('link', name='Перейти ко входу учителя').click()
    expect(teacher.get_by_label('Логин', exact=True)).to_have_value('teacher-smoke')
    expect(teacher.get_by_label('Пароль', exact=True)).to_have_value('')
    teacher.get_by_label('Пароль', exact=True).fill('browser-smoke-password')
    teacher.get_by_role('button', name='Войти', exact=True).click()
    expect(teacher.get_by_role('heading', name='Кабинет учителя')).to_be_visible()
    expect(teacher.locator('main a[href="/teacher/review"]:visible').first).to_be_visible()
    teacher.get_by_role('link', name='Создать класс', exact=True).click()
    expect(teacher.locator('#new-group input[name=name]')).to_be_visible()
    new_group = teacher.locator("details.ds-group-form")
    if not new_group.locator("input[name=name]").is_visible():
        new_group.locator("summary").click()
    teacher.get_by_label('Название группы').fill('10 А — браузерная проверка')
    teacher.get_by_role('button', name='Создать группу', exact=True).click()
    group_url = teacher.url
    teacher.get_by_role('button', name='Создать новый код группы').click()
    code = teacher.get_by_label('Код группы', exact=True).input_value()
    teacher.get_by_role('link', name='Выдать задание').click()
    teacher.get_by_label('Название задания').fill('Метеостанция')
    teacher.get_by_label('Цель', exact=True).fill('Проверьте три показания датчика A в report.pdf.'
                                               if real_analysis else 'Сравнить показания двух датчиков')
    teacher.get_by_label('Срок сдачи').fill((date.today() + timedelta(days=14)).isoformat())
    teacher.get_by_label('Материалы и инструкции').fill('Три измерения на каждом датчике')
    teacher.get_by_role('button', name='Выдать задание').click()
    assignment_url = teacher.url
    expect(teacher.get_by_role('heading', name='Прогресс класса')).to_be_visible()

    login(student, base + '/login', 'student-smoke')
    student.get_by_role('link', name='Ввести код группы').click()
    expect(student.locator('#group-code input[name=code]')).to_be_visible()
    join_group = student.locator("details#group-code")
    if not join_group.locator("input[name=code]").is_visible():
        join_group.locator("summary").click()
    student.get_by_label('Код группы от учителя').fill(code)
    student.get_by_role('button', name='Проверить код группы').click()
    student.get_by_role('button', name='Подтвердить вступление').click()
    expect(student).to_have_url(group_url)
    student.goto(base + '/')
    expect(student.get_by_role('heading', name='Задания групп')).to_be_visible()
    student.get_by_role('link', name='Все задания').click()
    expect(student.get_by_role('heading', name='Мои задания')).to_be_visible()
    student.get_by_role('link', name='Метеостанция').click()
    expect(student.get_by_text('Три измерения на каждом датчике')).to_be_visible()
    student.get_by_role('button', name='Создать проект по заданию').click()
    expect(student.get_by_text('Проект связан с заданием.')).to_be_visible()
    project_path = student.get_by_role('link', name='Обзор проекта', exact=True).get_attribute('href')
    assert teacher.goto(base + project_path).status == 403
    student.get_by_role('button', name='Предложить сопровождение учителю группы').click()

    teacher.goto(assignment_url)
    expect(teacher.get_by_role('link', name='Нужно согласовать сопровождение: 1')).to_be_visible()
    teacher.goto(base + '/supervision')
    teacher.get_by_role('button', name='Подтвердить', exact=True).click()
    teacher.goto(base + project_path)
    teacher.get_by_role('link', name='Задать критерии').click()
    teacher.get_by_label('Что должен подтвердить результат').fill(criterion)
    teacher.get_by_role('button', name='Добавить критерий').click()
    expect(teacher.get_by_text(criterion, exact=True)).to_be_visible()
    editor_path = '/next' + project_path
    student.goto(base + '/#my-projects')
    expect(student.locator('.flow-planner')).to_be_hidden()
    expect(student.locator('#my-projects input[type=search]')).to_be_in_viewport()
    search = student.locator('#my-projects input[type=search]')
    search.focus()
    search.fill('Метеостанция')
    search.press('Enter')
    expect(search).to_have_value('Метеостанция')
    expect(student.locator('#my-projects')).to_contain_text('Метеостанция')
    student.goto(base + '/#project-create')
    expect(student.locator('#project-name')).to_be_visible()
    student.goto(base + '/#student-results')
    expect(student.locator('.flow-planner')).to_be_hidden()
    expect(student.locator('#my-projects')).to_be_hidden()
    expect(student.locator('#student-results')).to_be_visible()
    exercise_project_studio(student, teacher, base, project_path)
    student.goto(base + editor_path)
    result_field = student.locator('textarea[name="result"]')
    evidence_note = student.locator('textarea[name^="evidence_note_"]')
    # The same pupil opens an older copy before the team draft changes.
    older = student.context.new_page()
    older.goto(base + editor_path)
    older.locator('textarea[name=result]').fill('Текст из другой вкладки <тест>')
    result_field.fill('Черновик результатов')
    student.locator('[data-tab=tasks]').click()
    student.go_back()
    expect(result_field).to_have_value('Черновик результатов')
    evidence_note.fill('Пояснение из черновика')
    expect(student.get_by_text('Текст сохранён в этой вкладке.', exact=False)).to_be_visible()
    student.once('dialog', lambda dialog: dialog.accept())
    student.reload()
    expect(result_field).to_have_value('Черновик результатов')
    expect(evidence_note).to_have_value('Пояснение из черновика')
    expect(student.get_by_text('Текст восстановлен.', exact=False)).to_be_visible()
    assert student.get_by_label('Файлы для сдачи').evaluate('input => input.files.length') == 0
    student.get_by_role('button', name='Сохранить черновик').click()
    expect(student.get_by_text('Результат этапа сохранён.', exact=True)).to_be_visible()
    expect(result_field).to_have_value('Черновик результатов')
    expect(evidence_note).to_have_value('Пояснение из черновика')
    expect(student.get_by_text('Текст восстановлен.', exact=False)).to_have_count(0)
    older.locator('textarea[name=result]').press('Control+s')
    expect(older.locator('[data-state=error].form-unsaved-note')).to_contain_text('уже изменён')
    older.once('dialog', lambda dialog: dialog.accept())
    older.reload()
    expect(older.locator('textarea[name=result]')).to_have_value('Черновик результатов')
    older.locator('.stage-recovery summary').click()
    expect(older.locator('.stage-recovery pre').first).to_have_text('Текст из другой вкладки <тест>')
    older.close()
    student.get_by_label('Файлы для сдачи').set_input_files(
        {'name': 'empty.txt', 'mimeType': 'text/plain', 'buffer': b''})
    student.get_by_role('button', name='Отправить учителю').click()
    expect(student.locator('.attachment-error')).to_contain_text('Файл «empty.txt» пуст.')
    assert urlsplit(student.url).path == editor_path
    student.get_by_label('Файлы для сдачи').set_input_files(
        [{'name': 'measurements.txt', 'mimeType': 'text/plain', 'buffer': b'Measurement v1'}, rich_test_uploads()[0]])
    expect(student.locator('.stage-files')).to_contain_text('текст или распознавание скана')
    expect(student.locator('.stage-files')).to_contain_text('извлечение текста')
    evidence_file = student.get_by_label('Файл для критерия')
    evidence_file.select_option(label='report.pdf')
    student.get_by_role('button', name='Убрать measurements.txt').click()
    expect(evidence_file).to_have_value('1')
    expect(evidence_file.locator('option:checked')).to_have_text('report.pdf')
    with student.expect_file_chooser() as picker:
        student.get_by_role('button', name='Добавить ещё').click()
    picker.value.set_files({'name': 'measurements.txt', 'mimeType': 'text/plain', 'buffer': b'Measurement v1'})
    expect(evidence_file.locator('option:checked')).to_have_text('report.pdf')
    evidence_note.fill('Пока есть один замер.')
    student.get_by_label('Файл для критерия').select_option(label='measurements.txt')
    # Saving text in place must not upload the provisional files or change their order.
    result_field.fill('Первый результат замеров')
    with student.expect_request(lambda r: r.url.endswith('/stages') and r.method == 'POST') as sent:
        result_field.press('Control+s')
    assert 'measurements.txt' not in sent.value.post_data
    assert sent.value.headers.get('x-m-flow-draft') == '1'
    expect(student.locator('.form-unsaved-note')).to_contain_text('Файлы выбраны и ждут отправки')
    expect(evidence_file.locator('option:checked')).to_have_text('measurements.txt')
    student.locator('.stage-preview-button').click()
    assert not page_errors, page_errors
    expect(student.locator('dialog.stage-preview[open]')).to_be_visible()
    preview = student.get_by_role('dialog', name='Предпросмотр сдачи')
    for item in (criterion, 'Первый результат замеров', 'measurements.txt', 'report.pdf', 'Пока есть один замер.'):
        expect(preview).to_contain_text(item)
    preview.get_by_role('button', name='К отправке').click()
    expect(preview).to_be_hidden()
    assert student.get_by_label('Файлы для сдачи').evaluate('input => input.files.length') == 2
    submit_stage(student, 'Первый результат замеров')
    teacher.goto(base + editor_path)
    expect(teacher.locator('.desk-submission')).to_contain_text('student-smoke')
    expect(teacher.locator('.studio-tool').get_by_role('link', name='report.pdf')).to_be_visible()
    student.goto(base + project_path + '/finish')
    expect(student.locator('.finish-summary header')).to_contain_text('Этап 1 на проверке')
    student.get_by_role('link', name='Посмотреть сдачу', exact=True).click()
    expect(student.locator('#stage-1-result')).to_be_visible()
    teacher.goto(base + project_path + '/finish')
    teacher.locator('.finish-summary header a').click()
    expect(teacher.locator('#review-detail')).to_contain_text('Первый результат замеров')
    print('PASS: editor draft recovery, local file validation, and named attachments for criteria.')

    teacher.goto(assignment_url)
    teacher.get_by_role('link', name='Ждёт проверки: 1').click()
    teacher.get_by_role('link', name='Открыть сдачу').click()
    expect(teacher.get_by_text('Первый результат замеров', exact=True)).to_be_visible()
    with teacher.expect_popup() as preview:
        teacher.get_by_role('link', name='Посмотреть measurements.txt в новой вкладке').click()
    expect(preview.value.get_by_text('Measurement v1', exact=True)).to_be_visible()
    preview.value.close()
    with teacher.expect_popup() as marked:
        teacher.get_by_role('link', name='Посмотреть report.pdf в новой вкладке').click()
    expect(marked.value.locator('[data-pin-help]')).to_be_visible(timeout=12000)
    marked.value.locator('#material-sheet img').click(position={'x': 40, 'y': 80})
    expect(marked.value.locator('#draft-pin')).to_be_visible()
    marked.value.get_by_label('Замечание', exact=True).fill('Подпиши оси графика')
    marked.value.get_by_role('button', name='Отправить замечание').click()
    expect(marked.value.locator('.material-note')).to_contain_text('Подпиши оси графика')
    marked.value.close()
    with teacher.expect_download() as event:
        teacher.locator('.submission-attachments').get_by_role('link', name='measurements.txt', exact=True).click()
    assert event.value.path().read_bytes() == b'Measurement v1'
    teacher.get_by_label('Решение по критерию').select_option('revise')
    teacher.get_by_label('Комментарий к критерию').fill('Добавьте два замера и единицы измерения.')
    teacher.get_by_role('button', name='На доработку', exact=True).click()
    teacher.get_by_role('link', name='К заданию').click()
    assert urlsplit(teacher.url).query == 'view=review'
    expect(teacher.get_by_role('link', name='На доработке: 1')).to_be_visible()

    student.goto(base + '/notifications')
    student.locator('.notifications-page').get_by_role('link', name=re.compile('Замечание к файлу')).click()
    expect(student.locator('.material-pin:target')).to_be_visible()
    student.locator('.material-pin:target').click()
    expect(student.locator('.material-note:target')).to_contain_text('Подпиши оси графика')
    student.goto(base + '/notifications')
    student.locator('.notifications-page').get_by_role('link', name=re.compile('К замечанию')).click()
    notice_target = urlsplit(student.url).fragment
    remark = student.locator('#' + notice_target)
    expect(remark.get_by_text('Добавьте два замера и единицы измерения.', exact=True)).to_be_visible()
    expect(remark.get_by_text('Отправка №1', exact=False)).to_be_visible()
    resume = remark.get_by_role('link', name='К результату этапа')
    student.wait_for_load_state('load')
    resume.focus()
    expect(resume).to_be_focused()
    resume.press('Enter')
    student.wait_for_url('**/next/project/*?stage=1')
    assert '/next/project/' in student.url and 'stage=1' in student.url
    expect(student.locator('.ln-stage-editor:visible')).to_contain_text('Добавьте два замера и единицы измерения.')
    note = 'Добавили три показания датчика A, единицы указаны в PDF.'
    student.get_by_label('Пояснение', exact=True).fill(note)
    student.get_by_label('Файлы для сдачи').set_input_files(
        {'name': 'too-large.pdf', 'mimeType': 'application/pdf', 'buffer': bytes(2 * 1024 * 1024 + 1)})
    student.get_by_role('button', name='Отправить исправления').click()
    expect(student.get_by_role('alert').filter(has_text='too-large.pdf')).to_be_visible()
    expect(student.get_by_label('Пояснение', exact=True)).to_have_value(note)
    files = [{'name': 'measurements.txt', 'mimeType': 'text/plain', 'buffer': b'Measurement v2'}]
    files.extend(rich_test_uploads() if real_analysis else rich_test_uploads()[:2])
    student.get_by_label('Файлы для сдачи').set_input_files(files)
    student.get_by_label('Файл для критерия').select_option(label='report.pdf')
    submit_stage(student, 'Средняя температура 20 градусов Цельсия', revision=True)
    student.locator('.studio-library').click()
    expect(student.locator('.library-item').first).to_be_visible()
    student.locator('.library-tabs a[href*="scope=notes"]').click()
    expect(student.locator('.library-note')).to_be_visible()
    student.locator('.library-note').click()
    expect(student.locator('.material-note').first).to_contain_text('Подпиши оси графика')
    student.goto(base + project_path + '/materials')
    student.locator('.library-compare').first.click()
    expect(student.locator('.comparison-side').first).to_contain_text('Первый результат замеров')
    expect(student.locator('.comparison-side').last).to_contain_text('Средняя температура 20 градусов Цельсия')
    expect(student.locator('.comparison-side').last).to_contain_text('Изменён')
    print('PASS: stale team draft recovery, quick save, submission preview, material notes and comparison.')
    teacher.goto(assignment_url)
    if real_analysis:
        teacher.get_by_role('checkbox', name='Разобрать · student-smoke').check()
        teacher.get_by_role('button', name='Разобрать выбранные сдачи').click()
        for attempt in range(90):
            if teacher.get_by_text('Разбор готов', exact=True).count():
                break
            teacher.wait_for_timeout(2000)
            teacher.get_by_role('link', name='Обновить статусы').click()
        expect(teacher.get_by_text('Разбор готов', exact=True)).to_be_visible()
    teacher.get_by_role('link', name='Открыть сдачу').click()
    expect(teacher.locator('[data-version="current"]').get_by_text('Средняя температура 20 градусов Цельсия')).to_be_visible()
    expect(teacher.locator('[data-version="current"]').get_by_text('Изменён', exact=False)).to_be_visible()
    expect(teacher.get_by_text('Пояснение изменено · Файл изменён')).to_be_visible()
    assert teacher.locator('.submission-attachments').get_by_role('link', name='measurements.txt', exact=True).count() == 2
    with teacher.expect_popup() as revision:
        teacher.locator('[data-version="current"]').get_by_role('link', name='Посмотреть report.pdf в новой вкладке').click()
    revision.value.get_by_role('button', name='Подтвердить исправление в этой версии').click()
    expect(revision.value.get_by_role('link', name='Исправление подтверждено')).to_be_visible()
    revision.value.close()
    if real_analysis:
        report = teacher.locator('#submission-analysis')
        expect(report.get_by_text('Критерии и цитаты')).to_be_visible()
        coverage = report.locator('details').filter(has_text='Что удалось прочитать')
        for filename in ('report.pdf', 'measurements.xlsx', 'scan.png'):
            item = coverage.get_by_role('listitem').filter(has_text=filename)
            expect(item).to_contain_text('распознан' if filename == 'scan.png' else 'прочитан')
        source = report.get_by_role('listitem').filter(has=teacher.locator('blockquote', has_text='20.1'))
        with teacher.expect_download() as event:
            source.get_by_role('link', name='report.pdf', exact=True).click()
        assert event.value.path().read_bytes() == files[1]['buffer']
        review_path = teacher.url
    if not real_analysis:
        from threading import Event
        started, release = Event(), Event()
        def demo_review(*args, **kwargs):
            started.set()
            assert release.wait(12)
            return dict(summary='Сводка', checks=[], files=[], recommendation='Сверить файл',
                        suggestions=['Укажи единицы измерения.'], question='Как рассчитано среднее?')
        with patch('submission_analysis.analyze', side_effect=demo_review):
            teacher.get_by_role('button', name='Запустить ИИ-разбор').click()
            expect(teacher.locator('[data-analysis-pending]')).to_be_visible()
            assert started.wait(5)
            comment = teacher.get_by_label('Комментарий ученикам')
            comment.fill('Мой черновик')
            release.set()
            expect(teacher.locator('#submission-analysis')).to_contain_text('Сводка', timeout=15000)
            expect(comment).to_have_value('Мой черновик')
            teacher.reload()
            expect(comment).to_have_value('Мой черновик')
            expect(teacher.locator('.rc-decision .form-unsaved-note')).to_contain_text('восстановлен')
            assert teacher.evaluate("Object.keys(sessionStorage).filter(k=>k.startsWith('mflow-review-draft-v1:')).length") == 1
        def copy_feedback(text):
            return teacher.locator('#submission-analysis li').filter(has_text=text).get_by_role('button', name='В комментарий')
        use = copy_feedback('Укажи единицы измерения.')
        comment.fill('А' * 2000)
        use.click()
        expect(comment).to_have_value('А' * 2000)
        expect(teacher.get_by_text('Для рекомендации не хватает места.', exact=False)).to_be_visible()
        comment.fill('Хорошая таблица.')
        use.click()
        use.click()
        expect(comment).to_have_value('Хорошая таблица.\nУкажи единицы измерения.')
        copy_feedback('Как рассчитано среднее?').click()
        expect(comment).to_have_value('Хорошая таблица.\nУкажи единицы измерения.\nКак рассчитано среднее?')
        comment.fill('Хорошая таблица. Сохрани обозначения на защите.')
    teacher.get_by_label('Решение по критерию').select_option('confirmed')
    teacher.get_by_role('button', name='Принять этап').click()
    expect(teacher.get_by_text('Этап принят. Следующий этап открыт.')).to_be_visible()
    if not real_analysis:
        # The success HTML can paint before deferred scripts have run.
        teacher.wait_for_load_state('load')
        expect(teacher.locator('[data-decided-draft]')).to_have_count(1)
        assert not teacher.evaluate("Object.keys(sessionStorage).some(k=>k.startsWith('mflow-review-draft-v1:'))")
    student.goto(base + project_path)
    expect(student.get_by_text('Подтверждено 1 из 1')).to_be_visible()
    student.get_by_role('link', name='Паспорт проекта').click()
    expect(student.get_by_text(criterion, exact=True)).to_be_visible()
    expect(student.locator('.passport-cover').get_by_text('Средняя температура 20 градусов Цельсия')).to_be_visible()
    assert student.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
    student.get_by_role('button', name='Сохранить версию для защиты').click()
    first_passport = student.url
    expect(student.locator('.passport-cover').get_by_text('Версия 1', exact=False)).to_be_visible()
    student.evaluate("""() => Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {
        writeText: async text => {window.copiedPassport = text;}
    }})""")
    copy = student.get_by_role('button', name='Скопировать ссылку')
    copy.click()
    expect(student.get_by_text('Ссылка скопирована.', exact=True)).to_be_visible()
    assert student.evaluate('window.copiedPassport') == first_passport
    student.evaluate("() => Object.defineProperty(navigator, 'clipboard', {value: undefined})")
    copy.click()
    expect(student.get_by_label('Ссылка на версию')).to_have_value(first_passport)
    if real_analysis:
        teacher.goto(base + project_path + '/history')
        report = teacher.get_by_text('Мой ИИ-разбор этой сдачи')
        report.click()
        expect(teacher.get_by_text('Критерии и цитаты')).to_be_visible()
        student.goto(base + project_path + '/history')
        expect(student.get_by_text('Мой ИИ-разбор этой сдачи')).to_have_count(0)

    for stage in range(2, 6):
        student.goto(assignment_url)
        student.get_by_role('link', name='Подготовить результат').click()
        submit_stage(student, f'Готовый результат этапа {stage}', presentation=stage == 5)
        teacher.goto(assignment_url)
        teacher.get_by_role('link', name='Открыть сдачу').click()
        expect(teacher.get_by_text(f'Готовый результат этапа {stage}', exact=True)).to_be_visible()
        teacher.get_by_role('button', name='Принять этап').click()

    student.goto(base + project_path + '/preparation')
    student.locator('#prep-problem').fill('Как сверить измерения?')
    student.get_by_role('button', name='Репетиция с таймером').click()
    dialog = student.get_by_role('dialog')
    expect(dialog).to_contain_text('Как сверить измерения?')
    dialog.get_by_role('button', name='Пауза').click()
    dialog.get_by_role('button', name='Дальше').click()
    expect(dialog.get_by_role('heading')).to_contain_text('2 / 5')
    dialog.get_by_role('button', name='Назад').click()
    student.keyboard.press('Escape')
    expect(dialog).not_to_be_visible()
    expect(student.locator('#prep-problem')).to_have_value('Как сверить измерения?')
    student.get_by_role('button', name='Сохранить план').click()
    expect(student.locator('#prep-problem')).to_have_value('Как сверить измерения?')
    student.goto(base + project_path + '/passport')
    sections = student.get_by_role('button', name='Разделы проекта')
    expect(sections).to_have_attribute('aria-expanded', 'false')
    sections.click()
    expect(student.get_by_role('navigation', name='Разделы проекта')).to_be_visible()
    sections.click()
    expect(student.get_by_role('navigation', name='Разделы проекта')).to_be_hidden()
    expect(student.get_by_role('link', name='Открыть презентацию')).to_have_attribute('href', 'https://example.com/slides')
    student.get_by_role('button', name='Сохранить версию для защиты').click()
    expect(student.locator('.passport-cover').get_by_text('Версия 2', exact=False)).to_be_visible()
    student.goto(first_passport)
    expect(student.get_by_role('link', name='Открыть презентацию')).to_have_count(0)

    student.goto(assignment_url)
    student.get_by_role('link', name='Подготовить видеозащиту').click()
    student.get_by_label('Ссылка на запись видео').fill('https://example.com/recording')
    student.get_by_label('Описание выступления').fill('Методика и результаты замеров')
    student.get_by_role('button', name='Отправить защиту учителю').click()
    expect(student.get_by_text('Запись ожидает проверки учителя.', exact=False)).to_be_visible()
    teacher.goto(assignment_url)
    teacher.get_by_role('link', name='Открыть сдачу').click()
    teacher.get_by_role('button', name='Принять видеозащиту').click()
    teacher.get_by_role('link', name='К заданию').click()
    expect(teacher.get_by_role('link', name='К оцениванию: 1')).to_be_visible()
    teacher.goto(group_url)
    teacher.get_by_role('link', name='Результаты по заданиям').click()
    teacher.get_by_role('link', name='Метеостанция').click()
    teacher.get_by_role('link', name='Выставить оценку').click()
    teacher.get_by_label('ФИО ученика').fill('Тестовый ученик')
    from grading import CRITERIA
    teacher.locator('select[name="criterion_1"]').select_option('0')
    teacher.get_by_role('button', name='Опубликовать оценку').click()
    expect(teacher.locator('select[name="criterion_2"]')).to_be_focused()
    expect(teacher.locator('#assessment-total')).to_have_text('Итого: 0 / 45')
    expect(teacher.locator('#assessment-form progress')).to_have_attribute('value', '1')
    for key, _, maximum in CRITERIA:
        teacher.locator(f'select[name="criterion_{key}"]').select_option(str(maximum))
    expect(teacher.locator('#assessment-total')).to_have_text('Итого: 45 / 45 · Оценка: 5')
    expect(teacher.get_by_role('button', name='К пропуску')).to_have_count(0)
    teacher.get_by_role('button', name='Опубликовать оценку').click()
    expect(teacher.get_by_text('Оценка опубликована.', exact=True)).to_be_visible()
    teacher.get_by_role('link', name='К заданию').click()
    expect(teacher.get_by_role('link', name='Оценка опубликована: 1')).to_be_visible()
    expect(teacher.get_by_text('Опубликована · 45 / 45 · оценка 5')).to_be_visible()
    student.goto(assignment_url)
    student.get_by_role('link', name='Посмотреть свои оценки').click()
    expect(student.get_by_text('Итого: 45 / 45 · Оценка: 5')).to_be_visible()

    student.goto(base + project_path + '/finish')
    expect(student.locator('.finish-summary')).to_contain_text('Проект завершён')
    expect(student.locator('.finish-summary')).to_contain_text('45 / 45')
    expect(student.locator('.finish-passport')).to_contain_text('Версия 2')
    expect(student.locator('.finish-summary header')).to_contain_text('45 / 45')
    expect(student.get_by_role('button', name='Разделы проекта')).to_have_attribute('aria-expanded', 'false')
    expect(student.locator('.finish-path li')).to_have_count(5)
    expect(student.locator('.finish-passport > a').first).to_have_attribute('href', project_path + '/passport')
    assert student.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
    print('PASS: rehearsal timer, presentation notes and personal summary.')
    login(outsider, base + '/teacher/login', 'outside-smoke')
    assert outsider.goto(first_passport).status == 403
    for path in (urlsplit(assignment_url).path, project_path, project_path + '/history', project_path + '/assessment', project_path + '/finish'):
        assert outsider.goto(base + path).status == 403, path
    if real_analysis:
        assert outsider.goto(review_path).status == 403
        print('PASS: real Ollama report, PDF original download, XLSX and OCR coverage, private report history.')
    # Disposable mailbox only. No transport or external recipient is used.
    import app
    from account_mail import MailSettings
    from account_recovery_cases import Mailbox
    box = Mailbox()
    with patch.dict(app.app.config, MAIL_SETTINGS=MailSettings('smtp.invalid', 587, 'fake', 'fake',
                    'sender@example.org', base, 'starttls'), MAIL_DISPATCHER=box):
        student.goto(base + '/profile/email')
        student.locator('#recovery-email').fill('student@example.org')
        student.locator('input[name=password]').fill('browser-smoke-password')
        student.get_by_role('button', name='Отправить подтверждение').click()
        student.wait_for_load_state('load')
        box.flush()
        student.goto(base + '/email/confirm#token=' + box.token())
        student.get_by_role('button', name='Подтвердить', exact=True).click()
        expect(student.locator('[data-access-state=confirmed]')).to_be_visible()
        recovery = browser.new_page(viewport={'width': 360, 'height': 820})
        recovery.set_default_timeout(10000)
        recovery.goto(base + '/forgot-password')
        recovery.locator('#recover-name').fill('student-smoke')
        recovery.locator('#recover-email').fill('student@example.org')
        recovery.locator('.auth-submit').click()
        expect(recovery.locator('[data-access-state=sent]')).to_be_visible()
        box.flush()
        recovery.goto(base + '/reset-password#token=' + box.token())
        recovery.locator('#reset-password').fill('new-browser-password')
        assert not urlsplit(recovery.url).fragment
        recovery.locator('#reset-repeat').fill('new-browser-password')
        recovery.get_by_role('button', name='Сменить пароль').click()
        recovery.get_by_role('link', name='Перейти ко входу').click()
        recovery.locator('#auth-username').fill('student-smoke')
        recovery.locator('#auth-password').fill('new-browser-password')
        recovery.locator('.auth-submit').click()
        recovery.wait_for_url(base + '/')
        recovery.goto(base + project_path + '/finish')
        expect(recovery.locator('.finish-summary')).to_contain_text('45 / 45')
        student.goto(base + project_path + '/finish')
        assert urlsplit(student.url).path == '/login'
        recovery.close()
    print('PASS: mailbox confirmation, password reset, revoked session and preserved grade.')
    print('PASS: criteria, revised evidence in the teacher review, mobile passport, saved versions and presentation.')
    print('PASS: class assignment, consent, five stages, return and resubmission, defense, grade and outsider isolation.')


if __name__ == '__main__':
    with classroom_server() as base, sync_playwright() as playwright:
        channel = os.environ.get('M_FLOW_BROWSER_CHANNEL')
        with playwright.chromium.launch(channel=channel) as browser:
            exercise(browser, base)
