"""Optional production view, using only disposable fixture databases."""
from contextlib import closing
from html import unescape
import json
import re
import unittest
import os
import test_postgres as pg_fixtures
import test_teacher_cabinet as fixtures


class LinearViewTests(unittest.TestCase):
    fixture_type = fixtures.TeacherCabinetTests
    @classmethod
    def setUpClass(cls):
        cls.fixture_type.setUpClass()
        cls.module = cls.fixture_type.module

    @classmethod
    def tearDownClass(cls):
        cls.fixture_type.tearDownClass()

    def setUp(self):
        self.fixture = self.fixture_type()
        self.fixture.setUp()
        self.client = self.fixture.client

    def sign_in(self, uid=3):
        self.fixture.sign_in(uid)

    def model(self, text):
        return json.loads(unescape(re.search(r'data-stages="([^"]*)"', text)[1]))

    def test_login_and_membership_are_required(self):
        for path in ('/next', '/next/project/2'):
            self.assertEqual(self.client.get(path).status_code, 302)
        self.sign_in(2)
        self.assertEqual(self.client.get('/next/project/2').status_code, 403)
        self.assertNotIn('data-orbit', self.client.get('/next/project/99999').text)

    def test_gets_are_read_only_and_show_actual_projects(self):
        self.sign_in()
        with closing(self.module.get_db()) as conn:
            conn.execute("UPDATE projects SET name='Настоящий проект' WHERE id=2")
            conn.commit()
        before = self.fixture.database_snapshot()
        for path in ('/next', '/next/project/2', '/next/project/2?stage=5'):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn('Настоящий проект', response.text)
            self.assertEqual(response.headers['Cache-Control'], 'no-store')
            self.assertEqual(self.fixture.database_snapshot(), before)

    def test_teacher_does_not_receive_unsent_draft(self):
        self.sign_in()
        self.assertEqual(self.fixture.post('/project/2/stages', data=dict(number='1', revision='0', action='save', result='Частный черновик ученика')).status_code, 302)
        self.assertIn('Частный черновик ученика', self.client.get('/next/project/2').text)
        self.sign_in(1)
        self.assertNotIn('Частный черновик ученика', self.client.get('/next/project/2').text)

    def test_acceptance_changes_real_orbit_progress(self):
        self.sign_in()
        self.assertEqual(self.fixture.post('/project/2/stages', data=dict(number='1', revision='0', action='submit', result='Результат исследования')).status_code, 302)
        self.sign_in(1)
        before = self.client.get('/next/project/2').text
        self.assertEqual(self.model(before)[0]['status'], 'review')
        self.assertIn('Принято 0 из 5', before)
        self.assertEqual(self.fixture.post('/project/2/stages', data=dict(number='1', revision='1', action='accept')).status_code, 302)
        after = self.client.get('/next/project/2').text
        self.assertEqual([s['status'] for s in self.model(after)], ['done', 'progress', 'locked', 'locked', 'locked'])
        self.assertIn('Принято 1 из 5', after)
        history = self.client.get('/next/project/2?tab=history').text
        self.assertIn('Этап 1 · Отправка №1', history)

    def test_overview_tracks_return_and_resubmission_for_both_roles(self):
        self.sign_in()
        self.assertEqual(self.fixture.post('/project/2/stages', data=dict(
            number='1', revision='0', action='submit', result='Первый результат')).status_code, 302)
        self.sign_in(1)
        self.assertEqual(self.fixture.post('/project/2/stages', data=dict(
            number='1', revision='1', action='return', teacher_comment='Добавьте измерения')).status_code, 302)
        for user in (1, 3):
            self.sign_in(user)
            self.assertIn('MFL-002 · На доработке', self.client.get('/next').text)
        self.assertEqual(self.fixture.post('/project/2/stages', data=dict(
            number='1', revision='2', action='submit', result='Добавили измерения')).status_code, 302)
        for user in (1, 3):
            self.sign_in(user)
            self.assertIn('MFL-002 · На проверке', self.client.get('/next').text)

    def test_task_and_history_links_work_without_javascript(self):
        self.sign_in()
        for tab in ('tasks', 'history'):
            page = self.client.get('/next/project/2?tab=' + tab).text
            self.assertIn(f'<section data-tab-panel="{tab}" >', page)
            self.assertIn('<section data-tab-panel="result" hidden>', page)
            self.assertIn(f'href="?stage=1&amp;tab={tab}" data-stage-link="0"', page)

    def test_roster_and_task_tab_share_project_scope_and_permissions(self):
        self.sign_in()
        with closing(self.module.get_db()) as conn:
            conn.execute("""INSERT INTO tasks(id,project_id,title,assignee_id,deadline,stage_number)
                            VALUES(66,2,'<Личная задача>',3,'2001-01-01',1)""")
            conn.execute("""INSERT INTO tasks(id,project_id,title,deadline)
                            VALUES(67,2,'Общая задача','2000-01-01')""")
            conn.commit()
        before = self.fixture.database_snapshot()
        for uid in (3, 1):
            self.sign_in(uid)
            team = self.client.get('/project/2/team').text
            self.assertIn('href="/next/project/2?tab=tasks&amp;assignee=3"', team)
            self.assertIn('href="/project/2?view_stage=1#task-66"', team)
            self.assertNotIn('Общая задача', team)
            tab = self.client.get('/next/project/2?tab=tasks&assignee=3').text
            for page in (team, tab):
                self.assertIn('&lt;Личная задача&gt;', page)
                self.assertNotIn('<Личная задача>', page)
            self.assertIn('Общая задача', tab)
            self.assertIn('data-due="overdue"', tab)
            self.assertIn('data-entry-stage="0"', tab)
            self.assertEqual('data-create-task' in tab, uid == 3)
            self.assertEqual('data-task-filter="mine"' in tab, uid == 3)
            self.assertEqual('name="role_text"' in team, uid == 3)
        self.assertEqual(self.fixture.database_snapshot(), before)

    def test_project_invitation_search_only_remembers_owned_project(self):
        self.fixture.add_candidate()
        self.sign_in()
        with closing(self.module.get_db()) as conn:
            conn.execute("INSERT INTO projects(id,name,owner_id) VALUES(88,'Ещё один проект',3)")
            conn.commit()
        self.assertIn('href="/teams?project=2#people"', self.client.get('/project/2/team').text)
        page = self.client.get('/teams?project=2&q=candidate').text
        self.assertIn('name="project" value="2"', page)
        self.assertIn('<option value="2" selected>', page)
        self.assertIn('href="/teams?project=2#people"', page)
        for invalid in ('3', '2x', '9' * 40):
            page = self.client.get('/teams?project=' + invalid).text
            self.assertNotIn('name="project" value=', page)
            self.assertNotIn('<option value="2" selected>', page)

    def test_new_routes_cannot_mutate_data(self):
        self.sign_in()
        before = self.fixture.database_snapshot()
        for path in ('/next', '/next/project/2'):
            self.assertEqual(self.fixture.post(path, data=dict(action='accept')).status_code, 405)
        self.assertEqual(self.fixture.database_snapshot(), before)

    def test_user_text_is_escaped_and_future_selection_is_clamped(self):
        self.sign_in()
        with closing(self.module.get_db()) as conn:
            conn.execute('UPDATE projects SET name=? WHERE id=2', ('<script>alert("project")</script>',))
            conn.commit()
        for value in ('5', 'bad', '-100', '999999999999999999999999'):
            page = self.client.get('/next/project/2?stage=' + value).text
            self.assertNotIn('<script>alert', page)
            self.assertIn('&lt;script&gt;', page)
            self.assertIn('data-selected="0"', page)

    def test_inline_editor_keeps_saved_and_invalid_work_in_context(self):
        self.sign_in()
        target = '/next/project/2?stage=1'
        form = dict(number='1', revision='0', action='save', result='Черновик', return_to=target)
        self.assertEqual(self.fixture.post('/project/2/stages', data=form).location, target)
        form.update(revision='1', action='submit', result='')
        response = self.fixture.post('/project/2/stages', data=form)
        self.assertEqual(response.status_code, 400)
        self.assertIn('ln-stage-editor', response.text)
        self.assertIn('role="alert"', response.text)
        self.assertIn('name="result"', response.text)

    def test_existing_forms_and_csrf_are_used_without_role_switching(self):
        self.sign_in()
        page = self.client.get('/next/project/2').text
        self.assertIn('action="/project/2/stages"', page)
        self.assertIn('name="return_to" value="/next/project/2?stage=1"', page)
        self.assertIn('name="csrf_token" value="test-form-token"', page)
        self.assertNotIn('Я учитель', page)
        self.assertNotIn('Алексей Морозов', page)
        self.assertEqual(self.client.post('/logout').status_code, 400)



@unittest.skipUnless(os.environ.get("M_FLOW_TEST_POSTGRES_URL"), "Requires disposable PostgreSQL")
class PostgresLinearViewTests(LinearViewTests):
    fixture_type = pg_fixtures.PostgresCabinetTests
