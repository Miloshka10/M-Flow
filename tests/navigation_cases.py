"""Shared navigation and home-state checks on disposable SQLite/PostgreSQL."""
from contextlib import closing
from html import unescape
import re
from interface import icon


class NavigationCases:
    def test_project_lists_page_results_and_search_beyond_first_page(self):
        project_ids = range(40, 67)
        student = 3
        teacher = 1
        with closing(self.module.get_db()) as conn:
            conn.executemany('INSERT INTO projects(id,name,owner_id) VALUES(?,?,?)',
                             [(pid, f'Мастерская {pid:03}', student) for pid in project_ids])
            conn.executemany('INSERT INTO project_members(project_id,user_id) VALUES(?,?)',
                             [(pid, uid) for pid in project_ids for uid in (student, teacher)])
            conn.execute("INSERT INTO project_stages(project_id,number,state) VALUES(40,1,'review')")
            conn.commit()
        before = self.database_snapshot()

        lists = (
            (student, '/', 'project_page', r'data-project-url="/project/(\d+)"', '?project_q=МАСТЕРСКАЯ+040&project_state=review'),
            (teacher, '/teacher', 'project_page', r'href="/project/(\d+)" class="teacher-board-link"', '?q=МАСТЕРСКАЯ+040&focus=review'),
            (student, '/next', 'page', r'class="ln-project-row" href="/next/project/(\d+)"', '?q=mfl-040'),
        )
        for uid, path, page_key, card, search in lists:
            with self.subTest(path=path):
                self.sign_in(uid)
                first = self.client.get(path)
                next_page = re.search(r'<a href="([^"]+)">Следующая страница</a>', first.text)
                self.assertIsNotNone(next_page)
                self.assertIn(f'{page_key}=2', next_page[1])
                second = self.client.get(unescape(next_page[1]))
                self.assertEqual(second.status_code, 200)
                last = self.client.get(f'{path}?{page_key}=999')
                self.assertEqual(re.findall(card, first.text), [str(pid) for pid in range(66, 54, -1)])
                self.assertEqual(re.findall(card, second.text), [str(pid) for pid in range(54, 42, -1)])
                self.assertEqual(re.findall(card, last.text), ['42', '41', '40', '2', '1'])
                self.assertIn('Страница 3 из 3', last.text)
                self.assertEqual(re.findall(card, self.client.get(path + search).text), ['40'])
                self.assertNotIn('Private project', first.text)
        self.assertEqual(self.database_snapshot(), before)

    def test_new_project_opens_in_focus_even_with_another_project_to_revise(self):
        with closing(self.module.get_db()) as conn:
            conn.execute("""INSERT INTO project_stages(project_id,number,state,reviewed_by,teacher_comment)
                            VALUES(1,1,'progress',1,'Уточни цель')""")
            conn.commit()
        self.sign_in(3)
        self.assertIn('<h2 id="focus-name">Owned project</h2>', self.client.get('/').text)
        response = self.post('/add_project', data={'name': 'Мой новый проект'})
        self.assertRegex(response.location, r'^/\?project=[0-9]+#home-project$')
        self.assertIn('<h2 id="focus-name">Мой новый проект</h2>', self.client.get(response.location).text)

    def test_home_cards_track_review_and_defense_not_task_percent(self):
        self.sign_in(3)
        def state():
            with closing(self.module.get_db()) as conn:
                values = self.module.load_project_states(conn, dict(id=3))
            self.assertNotIn(3, values, 'Foreign projects must not be included in card states')
            return values[2]
        self.assertEqual(state()['label'], 'Этап 1 · Выбор темы')
        with closing(self.module.get_db()) as conn:
            conn.execute("UPDATE tasks SET status='done' WHERE project_id=2")
            conn.execute("INSERT INTO project_stages(project_id,number,state) VALUES(2,1,'review')")
            conn.commit()
        self.assertEqual(state()['tone'], 'review')
        with closing(self.module.get_db()) as conn:
            conn.execute("UPDATE project_stages SET state='progress',reviewed_by=1 WHERE project_id=2")
            conn.commit()
        self.assertEqual(state()['label'], 'Этап 1 · Нужна доработка')
        with closing(self.module.get_db()) as conn:
            conn.execute("UPDATE project_stages SET state='done' WHERE project_id=2")
            conn.executemany("INSERT INTO project_stages(project_id,number,state) VALUES(2,?,'done')", [(n,) for n in range(2,6)])
            conn.execute("INSERT INTO project_defenses(project_id,state) VALUES(2,'draft')")
            conn.commit()
        self.assertEqual(state()['label'], 'Готов к защите')
        for defense, label, tone in [('submitted','Защита на проверке','review'),
                                     ('returned','Доработать защиту','revision'),
                                     ('accepted','Защита принята','accepted')]:
            with closing(self.module.get_db()) as conn:
                conn.execute('UPDATE project_defenses SET state=? WHERE project_id=2', (defense,))
                conn.commit()
            self.assertEqual(state(), dict(label=label, tone=tone, stages_done=5))
        page = self.client.get('/?project=2').text
        self.assertIn('href="/?project=2#home-project" data-project-url="/project/2" aria-current="true"', page)
        self.assertNotIn('data-project-url="/project/1" aria-current="true"', page)
        self.assertNotIn('Сменить проект', page)
        self.assertNotIn('class="cabinet-shortcuts', page)
        self.assertIn('Защита принята', page)
        # An inconsistent legacy defense must not hide an unfinished stage.
        with closing(self.module.get_db()) as conn:
            conn.execute('DELETE FROM project_stages WHERE project_id=2 AND number=3')
            conn.commit()
        self.assertEqual(state()['label'], 'Этап 3 · Можно начинать')

    def test_sidebar_preserves_selected_project_and_names_secondary_pages(self):
        self.sign_in(3)
        for path in ('/?project=1', '/?result_project=1', '/project/1/stages'):
            page = self.client.get(path).text
            for anchor in ('my-projects', 'student-results'):
                self.assertIn(f'href="/?project=1#{anchor}"', page)
        for path, title in (('/notifications','Уведомления'), ('/supervision','Руководитель проекта')):
            page = self.client.get(path).text
            self.assertIn(f'<h1>{title}</h1>', page)
            self.assertNotRegex(page, r'data-nav-key="home"[^>]*aria-current=')

    def test_shared_workspace_covers_all_existing_sections_without_get_writes(self):
        paths = ('/', '/project/1', '/project/1/stages', '/project/1/team', '/project/1/defense',
                 '/project/1/assessment', '/project/1/history', '/groups', '/teams', '/supervision',
                 '/notifications', '/profile', '/settings')
        for uid in (1, 3):
            self.sign_in(uid)
            before = self.database_snapshot()
            for path in paths:
                with self.subTest(user=uid, path=path):
                    page = self.client.get(path)
                    self.assertEqual(page.status_code, 200)
                    self.assertIn('class="mf-v2 ui-authenticated"', page.text)
                    self.assertEqual(page.text.count('/static/interface.css'), 1)
                    self.assertEqual(page.text.count('/static/flow.css'), 1)
                    self.assertEqual(page.text.count('class="ui-profile-link" href="/profile"'), 1)
                    self.assertNotIn('id="account-panel"', page.text)
                    ids = re.findall(r'(?<![-\w])id="([^"]+)"', page.text)
                    self.assertEqual(len(ids), len(set(ids)), 'Deep-link and form targets must be unique')
                    self.assertEqual(page.text.count('action="/logout"'), int(path == '/profile'))
                    self.assertIn('data-interface-shell=', page.text)
            self.assertEqual(self.database_snapshot(), before)

    def test_home_group_cards_are_escaped_and_limited_to_own_memberships(self):
        with closing(self.module.get_db()) as conn:
            conn.execute("INSERT INTO learning_groups(id,teacher_id,name) VALUES(700,1,?)", ('<img src=x onerror=alert(1)>',))
            conn.execute("INSERT INTO learning_groups(id,teacher_id,name) VALUES(701,2,'Secret class')")
            conn.execute('INSERT INTO learning_group_members(group_id,student_id,project_id) VALUES(700,3,2)')
            conn.commit()
        self.sign_in(3)
        before = self.database_snapshot()
        page = self.client.get('/').text
        self.assertIn('/groups/700', page)
        self.assertIn('&lt;img src=x onerror=alert(1)&gt;', page)
        self.assertNotIn('<img src=x onerror=alert(1)>', page)
        self.assertNotIn('/groups/701', page)
        self.assertNotIn('Secret class', page)
        self.assertEqual(self.database_snapshot(), before)

    def home_focus(self, project=2):
        self.sign_in(3)
        page = self.client.get(f'/?project={project}')
        self.assertEqual(page.status_code, 200)
        start = re.search(r'<section class="home-focus\b', page.text).start()
        return page.text[start:].split('<section class="workspace-projects"')[0]

    def test_navigation_roles_and_post_logout_remain_accessible(self):
        for uid, label, home, login in ((3, 'Мои проекты', '/', '/login'),
                                        (1, 'Кабинет', '/teacher', '/teacher/login')):
            self.sign_in(uid)
            page = self.client.get(home).text
            header = page.split('<header class="main-header')[1].split('</header>')[0]
            for text in (label, 'Учебные группы', 'Меню', 'Мой профиль', '/settings',
                         'class="ui-profile-link" href="/profile"'):
                self.assertIn(text, header)
            self.assertEqual('href="/supervision"' in header, uid == 1)
            for text in ('class="avatar"', 'action="/logout"', 'class="account-menu"'):
                self.assertNotIn(text, header)
            profile = self.client.get('/profile').text
            self.assertIn('Выйти из аккаунта', profile)
            self.assertEqual(self.client.get('/logout').status_code, 405)
            self.assertEqual(self.client.post('/logout').status_code, 400)
            self.assertEqual(self.post('/logout').location, login)
            self.assertNotEqual(self.client.get('/profile').status_code, 200)

    def test_teacher_cabinet_link_is_current_on_both_home_routes(self):
        self.sign_in(1)
        for path in ('/', '/teacher'):
            page = self.client.get(path)
            self.assertEqual(page.status_code, 200)
            header = page.text.split('<header class="main-header')[1].split('</header>')[0]
            self.assertRegex(header, r'<a href="/teacher"[^>]*data-nav-key="home"[^>]*aria-current="page"')
            self.assertIn('Кабинет', header)

    def test_home_switch_rejects_foreign_projects_and_never_writes(self):
        self.sign_in(3)
        with closing(self.module.get_db()) as conn:
            conn.execute('''INSERT INTO project_stages(project_id,number,state,reviewed_by,teacher_comment)
                            VALUES(1,1,'progress',1,'Уточни задачу')''')
            conn.commit()
        before = self.database_snapshot()
        for value in ('0', '-1', 'abc', '999999999999999999999'):
            self.assertEqual(self.client.get('/?project=' + value).status_code, 400)
        for value in ('3', '99999'):
            response = self.client.get('/?project=' + value)
            self.assertEqual(response.status_code, 403)
            self.assertNotIn('Private project', response.text)
        for pid, name in ((1, 'Owned project'), (2, 'Observed project')):
            self.assertIn(name, self.home_focus(pid))
        first = self.client.get('/').text
        self.assertIn('<h2 id="focus-name">Owned project</h2>', first)
        second = self.client.get('/?project=2').text
        attention = second.split('aria-labelledby="attention-title"')[1].split('aria-labelledby="upcoming-title"')[0]
        self.assertIn('href="/?project=1#home-project"', attention)
        self.assertIn('Этап 1 · Нужна доработка', attention)
        self.assertEqual(self.database_snapshot(), before)

    def test_home_tracks_return_resubmission_and_next_stage_without_old_feedback(self):
        self.assertIn('data-home-step="start"', self.home_focus())
        self.sign_in(3)
        self.assertEqual(self.post('/project/2/stages', data=dict(number=1, revision=0, action='save', result='Тема')).status_code, 302)
        draft = self.home_focus()
        self.assertIn('data-home-step="ready"', draft)
        self.assertIn('class="btn" href="/next/project/2?stage=1">Проверить и отправить', draft)
        self.assertIn('class="student-path-step work" aria-current="step"', draft)
        self.assertEqual(self.post('/project/2/stages', data=dict(number=1, revision=1, action='submit', result='Тема')).status_code, 302)
        review = self.home_focus()
        self.assertIn('data-home-step="await-review"', review)
        self.assertIn('class="student-path-step review" aria-current="step"', review)
        self.assertIn(icon('clock'), review)
        self.assertNotIn('class="btn"', review)
        self.sign_in(1)
        self.post('/project/2/stages', data=dict(number=1, revision=2, action='return', teacher_comment='Уточни <цель>'))
        focus = self.home_focus()
        self.assertIn('data-home-step="revise"', focus)
        self.assertIn('Уточни &lt;цель&gt;', focus)
        self.assertIn('class="student-path-step revision" aria-current="step"', focus)
        self.assertIn(icon('return'), focus)
        self.assertEqual(focus.count(icon('lock')), 4)
        self.assertIn('class="btn" href="/next/project/2?stage=1">Исправить работу', focus)
        self.assertIn('href="/next/project/2?stage=1"', self.client.get('/?project=2').text)
        self.sign_in(3)
        editor = self.client.get('/next/project/2?stage=1')
        self.assertEqual(editor.status_code, 200)
        self.assertIn('Уточни &lt;цель&gt;', editor.text)
        self.assertIn('Отправить исправления', editor.text)
        self.post('/project/2/stages', data=dict(number=1, revision=3, action='submit', result='Уточнение'))
        focus = self.home_focus()
        self.assertIn('data-home-step="await-review"', focus)
        self.assertNotIn('Уточни &lt;цель&gt;', focus)
        self.sign_in(1)
        self.post('/project/2/stages', data=dict(number=1, revision=4, action='accept'))
        focus = self.home_focus()
        self.assertIn('/next/project/2?stage=2', focus)
        self.assertIn('class="student-path-step accepted"', focus)
        self.assertIn('href="/next/project/2?stage=1"', focus)
        self.assertIn('href="/next/project/2?stage=2"', focus)
        self.assertNotIn('href="/next/project/2?stage=3"', focus)

    def test_home_finished_stages_and_defense_use_only_own_published_grade(self):
        self.add_candidate()
        with closing(self.module.get_db()) as conn:
            conn.execute('INSERT INTO project_members(project_id,user_id) VALUES(2,4)')
            conn.executemany("INSERT INTO project_stages(project_id,number,state) VALUES(2,?,'done')", [(n,) for n in range(1, 6)])
            conn.execute("INSERT INTO project_defenses(project_id,state,teacher_comment) VALUES(2,'returned','Исправь звук')")
            conn.commit()
        self.assertIn('Исправь звук', self.home_focus())
        with closing(self.module.get_db()) as conn:
            conn.execute("UPDATE project_defenses SET state='submitted' WHERE project_id=2")
            conn.commit()
        focus = self.home_focus()
        self.assertIn('data-home-step="defense-wait"', focus)
        self.assertNotIn('Исправь звук', focus)
        with closing(self.module.get_db()) as conn:
            conn.execute("UPDATE project_defenses SET state='accepted' WHERE project_id=2")
            conn.commit()
        self.seed_result_grade(project=2, student=3, state='draft')
        self.seed_result_grade(project=2, student=4, note='Чужая оценка')
        self.assertIn('Опубликованной оценки пока нет', self.home_focus())
        self.assertNotIn('Чужая оценка', self.home_focus())
        self.assertNotIn('data-home-step="completed"', self.home_focus())
        self.sign_in(3)
        summary = self.client.get('/project/2/finish').text
        self.assertIn('Защита принята', summary)
        self.assertIn('Оценка ещё не опубликована', summary)
        self.assertNotIn('45 / 45', summary)
        self.assertNotIn('Проект завершён', summary)
        with closing(self.module.get_db()) as conn:
            conn.execute("UPDATE project_assessments SET state='published' WHERE project_id=2 AND student_id=3")
            conn.commit()
        finish = self.home_focus()
        self.assertIn('data-home-step="completed"', finish)
        self.assertIn('45 / 45', finish)
        self.assertIn('href="/project/2/stages#stage-5-result"', finish)
        self.assertIn('href="/project/2/defense"', finish)
        self.assertIn('class="btn" href="/project/2/assessment">Посмотреть свои оценки', finish)
        self.assertNotIn('Чужая оценка', finish)
        summary = self.client.get('/project/2/finish').text
        self.assertIn('45 / 45', summary)
        self.assertIn('Проект завершён', summary)
        self.assertNotIn('Чужая оценка', summary)
        self.assertNotIn('<textarea', summary)
        self.sign_in(2)
        self.assertEqual(self.client.get('/project/2/finish').status_code, 403)

    def test_home_empty_entry_and_missing_teacher_keep_workflow_available(self):
        self.add_candidate()
        self.sign_in(4)
        before = self.database_snapshot()
        page = self.client.get('/').text
        for text in ('У тебя пока нет проектов', '/groups?join=1#group-code', 'Ввести код группы', 'Создать проект', '/teams#team-invitations'):
            self.assertIn(text, page)
        self.assertIn('id="student-results"', page)  # The sidebar result link must have a target even before the first project.
        self.assertIn('id="my-projects"', page)
        self.assertEqual(self.database_snapshot(), before)
        with closing(self.module.get_db()) as conn:
            conn.execute('DELETE FROM project_members WHERE project_id=2 AND user_id=1')
            conn.commit()
        focus = self.home_focus()
        self.assertIn('data-home-step="teacher-missing"', focus)
        self.assertIn('class="btn" href="/supervision?project=2">Принять приглашение', focus)
        self.sign_in(3)
        page = self.client.get('/?project=1&result_state=review').text
        self.assertIn('name="project" value="1"', page)
        self.assertIn('<details class="home-details" open>', page)

    def test_home_return_without_stored_comment_offers_a_clear_explanation(self):
        with closing(self.module.get_db()) as conn:
            conn.execute("INSERT INTO project_stages(project_id,number,state,reviewed_by) VALUES(2,1,'progress',1)")
            conn.commit()
        focus = self.home_focus()
        self.assertIn('data-home-step="revise"', focus)
        self.assertIn('Комментарий не указан', focus)
        with closing(self.module.get_db()) as conn:
            conn.execute("UPDATE project_stages SET state='done' WHERE project_id=2")
            conn.executemany("INSERT INTO project_stages(project_id,number,state) VALUES(2,?,'done')", [(n,) for n in range(2,6)])
            conn.execute("INSERT INTO project_defenses(project_id,state,teacher_comment) VALUES(2,'returned','   ')")
            conn.commit()
        self.assertIn('Комментарий не указан', self.home_focus())

    def test_project_navigation_is_shared_and_keeps_access_checks(self):
        self.sign_in(3)
        before = self.database_snapshot()
        for suffix in ('', '/team', '/stages', '/defense', '/assessment', '/materials'):
            page = self.client.get('/project/2' + suffix)
            self.assertEqual(page.status_code, 200)
            nav = page.text.split('<nav class="project-navigation"')[1].split('</nav>')[0]
            for label in ('Обзор', 'Работа над проектом', 'Команда'):
                self.assertIn(label, nav)
            self.assertEqual(self.client.get('/project/3' + suffix).status_code, 403)
        page = self.client.get('/project/2').text
        for target in ('/supervision', '/project/2/defense', '/project/2/assessment'):
            self.assertIn(f'href="{target}"', page)
        team = self.client.get('/project/2/team').text
        self.assertIn('/project/2#project-members', team)
        self.assertIn('Управление составом', team)
        self.assertNotIn('Удаление участников доступно на доске проекта.', team)
        self.assertEqual(self.database_snapshot(), before)

    def test_project_sections_and_role_specific_return(self):
        from html.parser import HTMLParser
        class Links(HTMLParser):
            def __init__(self, text):
                super().__init__(); self.items = []; self.feed(text)
            def handle_starttag(self, tag, attrs):
                if tag == 'a': self.items.append(dict(attrs))
        for uid, expected, target in (
            (3, ['home','plan','projects','groups','results','team'], '/?project=2#my-projects'),
            (1, ['home','review','projects','groups','supervision'], '/teacher#teacher-projects')):
            self.sign_in(uid)
            page = self.client.get('/project/2').text
            sidebar = page.split('aria-label="Основные разделы">')[1].split('</nav>')[0]
            self.assertEqual([a['data-nav-key'] for a in Links(sidebar).items], expected)
            self.assertIn(f'href="{target}" class="back"', page)
            nav = page.split('<nav class="project-navigation"')[1].split('</nav>')[0]
            self.assertEqual(nav.count('data-project-tab='), 6)
            self.assertIn('href="/project/2/materials" data-project-tab="materials"', nav)
            self.assertIn('href="/project/2/history" data-project-tab="history"', nav)
            self.assertIn('/project/2/history', page)
            self.assertIn('/project/2/assessment', self.client.get('/project/2/preparation').text)

    def test_muted_work_is_visible_only_in_full_feed_even_on_first_page(self):
        self.stage_post(3)
        self.sign_in(1)
        with closing(self.module.get_db()) as conn:
            conn.execute('INSERT INTO notification_preferences(user_id,muted) VALUES(1,1)')
            conn.commit()
        page = self.client.get('/notifications').text
        header, inbox = page.split('class="notifications-page"', 1)
        self.assertNotIn('work=stage-1-1', header)
        self.assertIn('work=stage-1-1#review-detail', inbox)

    def test_structure_result_actions_and_old_notifications_open_the_result(self):
        from notifications import notification_target
        with closing(self.module.get_db()) as conn:
            conn.execute("INSERT INTO project_stages(project_id,number,state,reviewed_by,teacher_comment) VALUES(2,1,'progress',1,'Уточните цель')")
            conn.commit()
        self.sign_in(3)
        for path in ('/?project=2','/project/2','/?result_project=2#student-results'):
            self.assertIn('href="/next/project/2?stage=1"', self.client.get(path).text)
        for target in ('/project/2/stages', '/project/2/stages#stage-1'):
            self.assertEqual(notification_target(dict(target=target, project_id=2, event_key='stage:2:1:2')), '/project/2/stages#stage-1-result')
        self.sign_in(1)
        self.assertRegex(self.client.get('/teacher').text, r'Текущий этап 1:[^<]+Нужна доработка')

    def test_structure_supervision_context_is_scoped_without_granting_access(self):
        code = self.supervision_code(teacher=2)
        self.sign_in(3)
        before = self.database_snapshot()
        page = self.client.get('/supervision?project=2')
        self.assertEqual(page.status_code, 200)
        self.assertIn('aria-label="Выбранный проект"', page.text)
        self.assertIn('href="/project/2"', page.text)
        self.assertEqual(self.client.get('/supervision?project=3').status_code, 403)
        self.assertEqual(self.client.get('/supervision?project=0').status_code, 400)
        self.assertEqual(self.database_snapshot(), before)
        preview = self.post('/supervision?project=2', data=dict(action='preview',code=code))
        self.assertEqual(preview.status_code, 200)
        self.assertIn('<option value="2" selected>', preview.text)
        self.assertNotIn('<option value="3"', preview.text)
        with closing(self.module.get_db()) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM supervision_requests').fetchone()[0], 0)

    def test_structure_new_student_keeps_team_invitations_without_duplicate_join(self):
        self.add_candidate(); self.sign_in(4)
        page = self.client.get('/').text
        self.assertEqual(page.count('href="/groups?join=1#group-code"'), 1)
        self.assertIn('href="/teams#team-invitations"', page)
        self.assertIn('href="/teams#people"', page)
        directory = self.client.get('/teams').text
        self.assertIn('id="team-invitations"', directory)
        self.assertIn('id="people"', directory)
        self.assertIn('Приглашений пока нет', directory)

    def test_structure_submission_returns_to_its_result_not_hidden_mobile_tab(self):
        from html import unescape
        self.sign_in(3)
        page = self.client.get('/project/2/stages').text
        form = re.search(r'<form method="post" action="/project/2/stages".*?</form>', page, re.S).group(0)
        target = unescape(re.search(r'name="return_to" value="([^"]+)"', form).group(1))
        response = self.post('/project/2/stages', data=dict(number=1, revision=0, action='submit',
                                                        result='Тема и план проекта', return_to=target))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith('#stage-1-result'))
        with closing(self.module.get_db()) as conn:
            self.assertEqual(conn.execute('SELECT state FROM project_stages WHERE project_id=2 AND number=1').fetchone()[0], 'review')

    def test_result_validation_reveals_the_failed_stage_without_changing_work(self):
        self.sign_in(3)
        before = self.database_snapshot()
        response = self.post('/project/2/stages', data=dict(number=1, revision=0,
            action='submit', result='', return_to='/project/2?view_stage=5#stage-5-tasks'))
        self.assertEqual(response.status_code, 400)
        self.assertIn('data-result-error-stage="1"', response.text)
        self.assertIn('role="alert" tabindex="-1" data-work-error', response.text)
        self.assertEqual(self.database_snapshot(), before)
        self.assertEqual(self.post('/project/2/stages', data=dict(number=1, revision=0,
            action='submit', result='Тема и план исследования')).status_code, 302)
        self.sign_in(1)
        before = self.database_snapshot()
        response = self.post('/project/2/stages', data=dict(number=1, revision=1,
            action='return', teacher_comment='', return_to='/project/2?view_stage=5#stage-5-tasks'))
        self.assertEqual(response.status_code, 400)
        self.assertIn('data-result-error-stage="1"', response.text)
        self.assertIn('При возврате укажите, что исправить.', response.text)
        self.assertEqual(self.database_snapshot(), before)
