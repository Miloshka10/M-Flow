from contextlib import closing
import os
import re
from unittest.mock import patch


ROOT = '/profile/manage'


class OwnerCases:
    def prepare_owner(self):
        env = patch.dict(os.environ, M_FLOW_OWNER_ID='3')
        env.start()
        self.addCleanup(env.stop)
        with closing(self.module.get_db()) as db:
            db.execute("UPDATE users SET username='Dev' WHERE id=3")
            db.execute("INSERT INTO account_emails(user_id,email) VALUES(3,'dev@example.org')")
            db.commit()
        self.sign_in(3)

    def open_owner(self):
        self.prepare_owner()
        self.assertEqual(self.post(ROOT, data=dict(action='unlock',password='test-password')).status_code,303)

    def change_owner_item(self, path, action, **data):
        html = self.client.get(path).text
        version = re.search('name="version" value="([a-f0-9]+)"', html)
        self.assertTrue(version)
        return self.post(path, data=dict(action=action, version=version.group(1), **data))

    def test_owner_access_and_csrf(self):
        self.assertEqual(self.client.get(ROOT).status_code,404)
        self.prepare_owner()
        self.assertIn(ROOT, self.client.get('/profile').text)
        self.assertNotIn('teacher-one',self.client.get(ROOT).text)
        self.assertEqual(self.client.post(ROOT,data=dict(action='unlock',password='test-password')).status_code,400)
        self.assertEqual(self.post(ROOT,data=dict(action='unlock',password='bad')).status_code,403)
        self.assertEqual(self.post(ROOT+'?id=1',data=dict(action='block')).status_code,403)
        with patch.dict(os.environ,M_FLOW_OWNER_ID=''):
            self.assertEqual(self.client.get(ROOT).status_code,404)
        self.sign_in(1)
        self.assertNotIn(ROOT, self.client.get('/profile').text)
        self.assertEqual(self.client.get(ROOT+'?tab=projects&id=1').status_code,404)
        self.assertEqual(self.post(ROOT+'?id=2',data=dict(action='delete')).status_code,404)
        with patch.dict(os.environ,M_FLOW_OWNER_ID='1'):
            self.assertEqual(self.client.get(ROOT).status_code,404)

    def test_owner_block_and_revoke(self):
        self.open_owner()
        old = self.module.new_session(self.module.get_db,self.module.SECRET_KEY,1)
        self.assertTrue(old)
        path=ROOT+'?id=1'
        version = re.search('name="version" value="([^"]+)"',self.client.get(path).text).group(1)
        self.assertEqual(self.change_owner_item(path,'block').status_code,303)
        self.assertEqual(self.post(path,data=dict(action='unblock',version=version)).status_code,409)
        self.assertIsNone(self.module.new_session(self.module.get_db,self.module.SECRET_KEY,1))
        with closing(self.module.get_db()) as db:
            self.assertIsNone(db.execute('SELECT 1 FROM auth_sessions WHERE user_id=1').fetchone())
        self.assertIn('teacher-one',self.client.get(ROOT+'?scope=blocked').text)
        self.assertEqual(self.change_owner_item(path,'unblock').status_code,303)
        self.assertTrue(self.module.new_session(self.module.get_db,self.module.SECRET_KEY,1))
        self.assertEqual(self.change_owner_item(path,'revoke').status_code,303)
        self.assertIn('Сеансы завершены',self.client.get(ROOT+'?tab=events').text)
        self.assertEqual(self.post(ROOT+'?id=3',data=dict(action='block',version='')).status_code,409)
        self.assertEqual(self.post(ROOT,data=dict(action='lock')).status_code,303)
        self.assertNotIn('teacher-one',self.client.get(ROOT).text)

    def test_owner_users_and_expiration(self):
        self.open_owner()
        with closing(self.module.get_db()) as db:
            db.execute("INSERT INTO users(id,username,password,role) VALUES(7,'extra',?,'student')",(self.password,))
            db.commit()
        path=ROOT+'?id=7'
        self.assertEqual(self.change_owner_item(path,'rename',name='DEV').status_code,409)
        self.assertEqual(self.change_owner_item(path,'rename',name='Вика').status_code,303)
        self.assertIn('Вика',self.client.get(ROOT+'?q=вика').text)
        self.assertEqual(self.change_owner_item(path,'role',role='teacher').status_code,303)
        self.assertEqual(self.change_owner_item(path,'delete',confirm='Вика',agree='yes').status_code,303)
        self.assertEqual(self.client.get(path).status_code,404)
        self.assertEqual(self.change_owner_item(ROOT+'?id=1','delete',confirm='teacher-one',agree='yes').status_code,409)
        self.assertEqual(self.change_owner_item(ROOT+'?id=1','retire',confirm='teacher-one',agree='yes').status_code,303)
        self.assertIsNone(self.module.new_session(self.module.get_db,self.module.SECRET_KEY,1))
        self.assertIn('teacher-one',self.client.get(ROOT+'?scope=retired').text)
        self.assertNotIn('Вернуть доступ',self.client.get(ROOT+'?id=1').text)
        with closing(self.module.get_db()) as db:
            self.assertTrue(db.execute('SELECT 1 FROM projects WHERE owner_id=1').fetchone())
            self.assertFalse(db.execute('SELECT password FROM users WHERE id=1').fetchone()[0])
            db.execute('UPDATE owner_grants SET expires=0')
            db.commit()
        self.assertNotIn('teacher-one',self.client.get(ROOT).text)
        self.assertEqual(self.post(ROOT+'?id=1',data=dict(action='block')).status_code,403)

    def test_owner_projects_and_confirmation(self):
        self.open_owner()
        path = ROOT+'?tab=projects&id=1'
        self.assertIn('Overdue task',self.client.get(path).text)
        self.assertIn('Private project',self.client.get(ROOT+'?tab=projects').text)
        self.assertEqual(self.change_owner_item(path,'rename',name='Тест <img>').status_code,303)
        self.assertIn('Тест &lt;img&gt;',self.client.get(path).text)
        self.assertEqual(self.change_owner_item(path,'delete',confirm='Тест <img>').status_code,409)
        self.assertEqual(self.change_owner_item(path,'delete',confirm='Тест <img>',agree='yes').status_code,303)
        self.assertEqual(self.client.get(path).status_code,404)
        with closing(self.module.get_db()) as db:
            self.assertFalse(db.execute('SELECT * FROM tasks WHERE project_id=1').fetchone())
            self.assertTrue(db.execute('SELECT * FROM tasks WHERE project_id=2').fetchone())
