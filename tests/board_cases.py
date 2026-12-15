"""Task board regressions shared by SQLite and isolated PostgreSQL."""
from contextlib import closing
from datetime import date
from unittest.mock import patch


class TaskBoardCases:
    def board_task(self, task_id=3):
        with closing(self.module.get_db()) as conn:
            return dict(conn.execute('SELECT * FROM tasks WHERE id=?', (task_id,)).fetchone())

    def test_studio_task_details_and_large_list_only_for_current_team(self):
        self.sign_in(3)
        url = '/next/project/2/task-index'
        with closing(self.module.get_db()) as conn:
            conn.executemany("""INSERT INTO tasks(project_id,title,status,description,stage_number,assignee_id)
                            VALUES(2,?,'todo','Подробности для команды',1,3)""",
                             [(f'Работа {i}',) for i in range(90)])
            conn.commit()
        page = self.client.get('/next/project/2').text
        self.assertNotIn('Работа 85', page)
        self.assertNotIn('Подробности для команды', page)
        self.assertIn('Мои задачи <small>90</small>', page)
        result = self.client.get(url)
        self.assertEqual(len(result.json['tasks']), 91)
        self.assertIn('no-store', result.headers['Cache-Control'])
        self.assertNotIn('Подробности', result.text)
        self.assertTrue(all(t['editable'] for t in result.json['tasks']))
        path = url + '/' + result.json['tasks'][-1]['id']
        self.assertEqual(self.client.get(path).json['description'], 'Подробности для команды')
        self.assertEqual(self.client.get(url + '/1').status_code, 404)
        self.sign_in(1)
        self.assertFalse(any(t['editable'] for t in self.client.get(url).json['tasks']))
        self.assertEqual(self.client.get(path).json['version'], '')
        with closing(self.module.get_db()) as db:
            db.execute('DELETE FROM project_members WHERE project_id=2 AND user_id=1')
            db.commit()
        for address in (url, path):
            response = self.client.get(address)
            self.assertIn(response.status_code, (403,404))
            self.assertNotIn('Работа 85', response.text)
            self.assertNotIn('Подробности', response.text)
            self.assertIn('no-store', response.headers['Cache-Control'])

    def test_studio_compact_move_requires_expected_and_does_not_read_full_board(self):
        self.sign_in(3)
        url = '/project/1/status'
        data = dict(task_id=1, status='done', response='task')
        self.assertEqual(self.post(url, json=data).status_code, 400)
        data['expected'] = 'todo'
        self.assertEqual(self.client.post(url, json=data).status_code, 400)
        with patch.object(self.module, 'get_tasks', side_effect=AssertionError('full board reload')):
            moved = self.post(url, json=data)
        self.assertEqual(set(moved.json), {'success','task'})
        self.assertEqual(moved.json['task']['status'], 'done')
        self.assertEqual(moved.json['task']['due'], 'completed')
        self.assertTrue(moved.json['task']['editable'])
        self.assertEqual(self.post(url, json=data).status_code, 409)
        self.assertEqual(self.post(url, json=dict(data, task_id=2)).status_code, 403)
        self.sign_in(1)
        self.assertEqual(self.post(url, json=data).status_code, 403)

    def test_studio_form_and_priority_conflict_do_not_overwrite_newer_task(self):
        self.sign_in(3)
        headers = {'X-M-Flow-Task':'1'}
        create = '/project/2/add'
        form = dict(title='Версия 1',description='Условие',assignee_id='3',priority='high',stage_number='2')
        self.assertEqual(self.client.post(create, data=form, headers=headers).status_code, 400)
        for invalid in [dict(title=' '), dict(deadline='bad'), dict(priority='x'), dict(assignee_id='1')]:
            self.assertEqual(self.post(create, data=dict(form, **invalid), headers=headers).status_code, 400)
        row = self.post(create, data=form, headers=headers).json['task']
        task = int(row['id'])
        edit = '/project/2/edit/' + str(task)
        url = '/next/project/2/task-index/' + str(task)
        self.assertEqual(self.post(edit, data=form, headers=headers).status_code, 409)
        form['task_version'] = self.client.get(url).json['version']
        form['title'] = 'Версия 2'
        move = dict(task_id=task, expected='todo', status='progress', response='task')
        self.assertEqual(self.post('/project/2/status', json=move).status_code, 200)
        saved = self.post(edit, data=form, headers=headers)
        self.assertEqual(saved.json['task']['status'],'progress')
        self.assertEqual(self.post(edit,data=dict(form,title='Старое'),headers=headers).status_code,409)
        form['task_version'] = self.client.get(url).json['version']
        priority = dict(task_id=task,priority='low',expected='high')
        self.assertEqual(self.post('/project/2/priority',json=priority).status_code,200)
        self.assertEqual(self.post('/project/2/priority',json=priority).status_code,409)
        self.assertEqual(self.post(edit, data=form, headers=headers).status_code,409)
        self.assertEqual(self.board_task(task)['title'],'Версия 2')
        self.assertEqual(self.board_task(task)['priority'],'low')
        with patch.object(self.module, 'is_project_owner', return_value=True):
            self.sign_in(1)
            for path,payload in [(create,form),(edit,form),('/project/2/delete/'+str(task),{})]:
                self.assertEqual(self.post(path, data=payload, headers=headers).status_code,403)
            self.assertEqual(self.post('/project/2/priority',json=priority).status_code,403)
        self.assertEqual(self.board_task(task)['priority'],'low')

    def test_plan_update_and_undo_preserve_scope_with_no_stale_write(self):
        self.sign_in(3)
        data = dict(task_id=1, project_id=1, expected='todo', status='progress')
        url = '/plan?mine=1&q=Overdue&project=1&when=overdue&next=https://example.com'
        self.assertIn(self.client.post(url, data=data).status_code, (400, 403))
        self.assertEqual(self.board_task(1)['status'], 'todo')
        response = self.post(url, data=data)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.location, '/plan?mine=1&q=Overdue&project=1&when=overdue#plan-list')
        self.assertEqual(self.board_task(1)['status'], 'progress')
        self.assertIn('Отменить', self.client.get(response.location).text)
        self.assertNotIn('Отменить', self.client.get(url).text)
        self.post(url, data=dict(data, expected='progress', status='done'))
        self.assertEqual(self.board_task(1)['done'], 1)
        stale = self.post(url, data=data, follow_redirects=True)
        self.assertIn('Статус уже изменился', stale.text)
        self.assertNotIn('Отменить', stale.text)
        self.assertEqual(self.post('/project/1/status', json=dict(task_id=1, expected='todo', status='progress')).status_code, 409)
        self.assertEqual(self.board_task(1)['status'], 'done')
        self.post(url, data=dict(data, expected='done', status='progress'))
        self.assertEqual(self.board_task(1)['done'], 0)
        self.assertEqual(self.board_task(1)['status'], 'progress')

    def test_plan_requires_current_membership_and_personal_scope(self):
        self.seed_deadline_cases()
        self.sign_in(3)
        data = dict(task_id=1, project_id=1, expected='todo', status='progress')
        before = self.database_snapshot()
        for pid, tid in ((1, 2), (2, 1), (2, 24), (3, 25)):
            self.assertEqual(self.post('/plan', data=dict(data, project_id=pid, task_id=tid)).status_code, 403)
        for key, value in (('task_id', '9'*100), ('expected', ''), ('status', 'bad'), ('project_id', '-1')):
            self.assertEqual(self.post('/plan', data=dict(data, **{key: value})).status_code, 400)
        self.sign_in(1)
        self.assertEqual(self.post('/plan', data=data).status_code, 403)
        self.sign_in(3)
        self.assertEqual(self.database_snapshot(), before)
        with closing(self.module.get_db()) as conn:
            conn.execute('DELETE FROM project_members WHERE project_id=1 AND user_id=3')
            conn.commit()
        self.assertEqual(self.post('/plan', data=data).status_code, 403)
        self.assertEqual(self.board_task(1)['status'], 'todo')
        self.assertNotIn('Owned project', self.client.get('/plan?project=1').text)

    def test_plan_scope_follows_week_mode_search_and_exact_dates(self):
        self.seed_deadline_cases()
        self.sign_in(3)
        with closing(self.module.get_db()) as conn:
            conn.execute("INSERT INTO tasks(id,project_id,title,deadline,assignee_id,priority) VALUES(29,2,'Мост','2026-10-20',3,'high')")
            conn.commit()
        with patch.object(self.module, 'business_today', return_value=date(2026, 10, 13)):
            page = self.client.get('/plan?q=МОСТ&project=2&mode=important&when=range&start=2026-10-20').text
            self.assertIn('data-plan-task="29"', page)
            self.assertIn('aria-label="Вт, 20.10.2026 · задач 1"', page)
            self.assertIn('project=2&amp;when=2026-10-20', page)
            self.assertNotIn('data-plan-task="21"', page)
            team = self.client.get('/plan?mode=team&project=2').text
            self.assertIn('data-plan-task="21"', team)
            self.assertNotIn('data-plan-task="20"', team)
            self.assertIn('data-plan-task="26"', self.client.get('/plan?when=undated').text)
            self.assertNotIn('data-plan-task="29"', self.client.get('/plan?when=week').text)
            self.assertNotIn('9999-12-31', self.client.get('/plan?when=9999-12-31').text)

    def test_home_choice_respects_review_then_personal_deadlines_and_explicit_selection(self):
        self.seed_deadline_cases()
        self.sign_in(3)
        with closing(self.module.get_db()) as conn:
            conn.execute("INSERT INTO projects(id,name,owner_id) VALUES(50,'Newest',3)")
            conn.commit()
        with patch.object(self.module, 'business_today', return_value=date(2026, 10, 13)):
            self.assertIn('<h2 id="focus-name">Observed project</h2>', self.client.get('/').text)
            with closing(self.module.get_db()) as conn:
                conn.execute("INSERT INTO project_stages(project_id,number,state) VALUES(2,1,'review')")
                conn.commit()
            self.assertIn('<h2 id="focus-name">Owned project</h2>', self.client.get('/').text)
            with closing(self.module.get_db()) as conn:
                conn.execute("UPDATE project_stages SET state='progress', reviewed_by=1 WHERE project_id=2")
                conn.commit()
            self.assertIn('<h2 id="focus-name">Observed project</h2>', self.client.get('/').text)
            self.assertIn('<h2 id="focus-name">Newest</h2>', self.client.get('/?project=50').text)

    def test_task_board_create_edit_and_legacy_forms_preserve_stage_description(self):
        self.sign_in(3)
        self.assertEqual(self.post('/project/2/add', data=dict(title='New documented task', description='Expected result',stage_number='5',assignee_id='3',return_to='/project/2?stage=5#task-board')).location, '/project/2?stage=5#task-board')
        with closing(self.module.get_db()) as conn:
            tid=conn.execute("SELECT id FROM tasks WHERE title='New documented task'").fetchone()[0]
        self.assertEqual((self.board_task(tid)['description'],self.board_task(tid)['stage_number']), ('Expected result',5))
        self.post(f'/project/2/edit/{tid}',data=dict(title='Edited title',assignee_id='3'))
        self.assertEqual((self.board_task(tid)['description'],self.board_task(tid)['stage_number']), ('Expected result',5))
        self.post(f'/project/2/edit/{tid}',data=dict(title='Edited title',description='New description',stage_number='2',assignee_id='3'))
        self.assertEqual((self.board_task(tid)['description'],self.board_task(tid)['stage_number']), ('New description',2))
        self.post(f'/project/2/edit/{tid}',data=dict(title='Edited title',description='',stage_number='',assignee_id='3'))
        self.assertEqual((self.board_task(tid)['description'],self.board_task(tid)['stage_number']), ('',None))

    def test_task_board_invalid_fields_cannot_write_and_create_preserves_input(self):
        self.sign_in(3)
        before=self.database_snapshot()
        for raw in ('0','6','1.0','01','-1','stage-2','9'*100):
            response=self.post('/project/2/add',data=dict(title='Keep my title',description='Keep my text',stage_number=raw,return_to='/project/2?mine=1&stage=2#task-board'))
            self.assertEqual(response.status_code,400)
            self.assertIn('Keep my text',response.text)
            self.assertIn('data-open-create="1"',response.text)
            self.assertIn('data-project-url="/project/2"',response.text)
            self.assertIn('name="mine" value="1"',response.text)
            self.assertEqual(self.database_snapshot(),before)
            self.post('/project/2/edit/3',data=dict(title='Denied edit',stage_number=raw))
            self.assertEqual(self.database_snapshot(),before)
        response=self.post('/project/2/add',data=dict(title='Keep title',description='x'*3001))
        self.assertEqual(response.status_code,400)
        self.post('/project/2/edit/3',data=dict(description='x'*3001))
        self.assertEqual(self.database_snapshot(),before)

    def test_task_board_stage_and_assignee_filters_are_scoped_and_read_only(self):
        with closing(self.module.get_db()) as conn:
            conn.executemany('INSERT INTO tasks(id,project_id,title,stage_number,assignee_id) VALUES(?,?,?,?,?)',[
                (21,2,'Stage two assigned',2,3),(22,2,'Stage five unassigned',5,None),(23,3,'Foreign task secret',2,2)])
            conn.commit()
        self.sign_in(3)
        before=self.database_snapshot()
        self.assertEqual(self.board_ids(self.client.get('/project/2?stage=2&assignee=3').text),[21])
        self.assertEqual(self.board_ids(self.client.get('/project/2?stage=5&assignee=none').text),[22])
        self.assertEqual(self.board_ids(self.client.get('/project/2?stage=none').text),[3])
        plain=self.client.get('/project/2').text
        for args in ('stage=6','assignee=2','column=invalid'):
            self.assertEqual(self.client.get('/project/2?'+args).text,plain)
        self.assertNotIn('Foreign task secret',plain)
        self.assertEqual(self.database_snapshot(),before)

    def test_task_board_roles_csrf_and_foreign_task_edits_are_denied(self):
        self.add_candidate()
        with closing(self.module.get_db()) as conn:
            conn.execute('INSERT INTO project_members(project_id,user_id) VALUES(2,4)')
            conn.commit()
        for user in (1,2,4):
            self.sign_in(user)
            before=self.database_snapshot()
            for path in ('/project/2/add','/project/2/edit/3'):
                self.assertEqual(self.post(path,data=dict(title='Denied',description='Denied',stage_number='5')).status_code,403)
            self.assertEqual(self.database_snapshot(),before)
        self.sign_in(3)
        before=self.database_snapshot()
        self.assertEqual(self.client.post('/project/2/add',data=dict(title='No token',stage_number='5')).status_code,400)
        self.assertEqual(self.client.post('/project/2/edit/3',data=dict(description='No token')).status_code,400)
        self.post('/project/2/edit/1',data=dict(title='Foreign id',description='Denied',stage_number='5'))
        self.assertEqual(self.database_snapshot(),before)

    def test_task_board_task_completion_never_accepts_stage_or_changes_history(self):
        self.sign_in(3)
        self.post('/project/2/edit/3',data=dict(title='Task for documentation',description='Ready',stage_number='5',assignee_id='3'))
        with closing(self.module.get_db()) as conn:
            before=[tuple(r) for r in conn.execute('SELECT * FROM project_stages ORDER BY project_id,number')]
        events=self.history_rows(project=2)
        self.assertEqual(self.post('/project/2/status',json=dict(task_id=3,status='done')).status_code,200)
        with closing(self.module.get_db()) as conn:
            self.assertEqual([tuple(r) for r in conn.execute('SELECT * FROM project_stages ORDER BY project_id,number')],before)
        self.assertEqual(self.history_rows(project=2),events)
        self.assertEqual(self.board_task()['stage_number'],5)

    def test_task_board_reports_filters_and_safe_returns_survive_form_posts(self):
        from task_board import board_return
        self.sign_in(3)
        target='/project/2?mine=1&stage=3&column=progress#task-3'
        self.assertEqual(self.post('/project/2/task/3/update',data=dict(body='Report stays',return_to=target)).location,target)
        self.assertEqual(self.post('/project/2/edit/3',data=dict(title='Updated',stage_number='3',assignee_id='3',return_to=target)).location,target)
        self.assertEqual(self.post('/project/2/delete/3',data=dict(return_to='/project/2?mine=1#task-board')).location,'/project/2?mine=1#task-board')
        self.assertIsNotNone(self.board_task())
        for url in ('https://example.com','//example.com','http://[invalid','/project/3','\\\\evil','\n/project/2'):
            self.assertEqual(board_return(2,url),'/project/2#task-board')
        with closing(self.module.get_db()) as conn:
            self.assertEqual(conn.execute('SELECT body FROM task_updates WHERE task_id=3').fetchone()[0],'Report stays')

    def test_task_board_escaped_content_and_initialization_keep_existing_data(self):
        from task_board import initialize_task_board
        self.sign_in(3)
        self.post('/project/2/edit/3',data=dict(title='<b>Title</b>',description='<script>alert(1)</script>',stage_number='4',assignee_id='3'))
        before=self.database_snapshot()
        with closing(self.module.get_db()) as conn:
            initialize_task_board(conn); initialize_task_board(conn); conn.commit()
        page=self.client.get('/project/2').text
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;',page)
        self.assertNotIn('<script>alert(1)</script>',page)
        self.assertIn('Этап 4 <svg',page)
        self.assertIn('class="board-disclosure task-details"',page)
        self.assertIn('/static/task-board.js',page)
        self.assertEqual(self.database_snapshot(),before)

    def test_task_board_owner_change_during_edit_is_rechecked_under_lock(self):
        self.sign_in(3)
        before=self.database_snapshot()
        # Simulate an out-of-date initial route check. The transaction remains authoritative.
        with patch.object(self.module,'is_project_owner',return_value=True):
            self.assertEqual(self.post('/project/1/add',data=dict(title='Forbidden',stage_number='2')).status_code,403)
            self.assertEqual(self.post('/project/1/edit/1',data=dict(title='Forbidden',stage_number='2')).status_code,403)
        self.assertEqual(self.database_snapshot(),before)
