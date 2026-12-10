"""Prepare a returned and revised submission for the online demo."""
from contextlib import closing
from datetime import timedelta
from hashlib import sha256
import os
from pathlib import Path

from werkzeug.security import generate_password_hash

from cloud_demo import verify_demo_settings
from app import get_db
from database import insert_id
from deadlines import business_today
from project_criteria import configure
from project_rules import create_owned_project
from project_stages import change_stage

PROJECT = 'Метеостанция'
SOURCES = Path(__file__).with_name('demo_materials')
CRITERIA = (
    'В protocol.pdf указано время измерений.',
    'В readings.xlsx указаны три замера датчика B.',
    'На sensor-card.png указана высота датчика над полом.',
    'В protocol.pdf указана модель термометра.',
)


def attachments():
    files = []
    for name in ('protocol.pdf', 'readings.xlsx', 'sensor-card.png'):
        content = (SOURCES / name).read_bytes()
        files.append((name, len(content), sha256(content).hexdigest(), content))
    return files


def seed():
    verify_demo_settings()
    password = os.environ.get('M_FLOW_CLOUD_DEMO_PASSWORD', '')
    if len(password) < 12:
        raise SystemExit('Демо требует отдельный пароль длиной от 12 символов.')
    with closing(get_db()) as conn:
        usernames = {row['username'] for row in conn.execute('SELECT username FROM users')}
        if usernames:
            if usernames != {'demo-student', 'demo-teacher'}:
                raise SystemExit('Демобаза содержит посторонние аккаунты.')
            if not conn.execute('SELECT 1 FROM projects WHERE name=?', (PROJECT,)).fetchone():
                raise SystemExit('Не найден демонстрационный проект.')
            return

        teacher = dict(id=insert_id(conn, 'INSERT INTO users(username,password,role) VALUES(?,?,?)',
                                    ('demo-teacher', generate_password_hash(password), 'teacher')), role='teacher')
        student = dict(id=insert_id(conn, 'INSERT INTO users(username,password,role) VALUES(?,?,?)',
                                    ('demo-student', generate_password_hash(password), 'student')), role='student')
        group_id = insert_id(conn, 'INSERT INTO learning_groups(teacher_id,name,description) VALUES(?,?,?)',
                             (teacher['id'], '10 А · демо', 'Учебные примеры для показа M-Flow.'))
        conn.execute('INSERT INTO learning_group_members(group_id,student_id) VALUES(?,?)', (group_id, student['id']))
        assignment_id = insert_id(conn, '''INSERT INTO group_assignments(group_id,title,goal,due_on,materials)
            VALUES(?,?,?,?,?)''', (group_id, PROJECT, 'Сравнить показания двух датчиков в одном кабинете.',
                                    (business_today() + timedelta(days=14)).isoformat(),
                                    'Сдайте протокол, таблицу и карточку установки.'))
        project_id = create_owned_project(conn, student['id'], PROJECT)
        conn.execute('INSERT INTO project_members(project_id,user_id) VALUES(?,?)', (project_id, teacher['id']))
        conn.execute('INSERT INTO group_assignment_projects(assignment_id,student_id,project_id) VALUES(?,?,?)',
                     (assignment_id, student['id'], project_id))
        conn.commit()

        change_stage(conn, project_id, student, dict(number='1', revision='0', action='submit',
                     result='Тема: насколько различаются показания двух датчиков в одном кабинете.'))
        change_stage(conn, project_id, teacher, dict(number='1', revision='1', action='accept'))
        for title in CRITERIA:
            configure(conn, project_id, teacher, dict(number='2', action='add', title=title))

        change_stage(conn, project_id, student, dict(number='2', revision='0', action='submit',
                     result='Провели три измерения на двух датчиках.'))
        change_stage(conn, project_id, teacher, dict(number='2', revision='1', action='return',
                     teacher_comment='Приложите протокол, таблицу замеров и карточку установки.'))
        change_stage(conn, project_id, student, dict(number='2', revision='2', action='submit',
                     result='Добавили протокол, таблицу замеров и карточку установки.'),
                     attachments=attachments())


if __name__ == '__main__':
    seed()
