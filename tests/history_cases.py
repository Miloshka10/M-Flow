"""History regressions shared by the SQLite and isolated PostgreSQL suites."""
from contextlib import closing
from io import BytesIO
import re
from unittest.mock import patch
from submission_attachments import FILE_SIZE


class WorkHistoryCases:
    def test_editor_detects_first_criterion_added_while_writing(self):
        self.sign_in(3)
        html = self.client.get('/next/project/2?stage=1').text
        version = re.search('name="criteria_version" value="([a-f0-9]+)"', html)[1]
        self.sign_in(1)
        added = self.post('/project/2/criteria', data=dict(action='add', number='1', title='Метод измерения'))
        self.assertEqual(added.status_code, 302)
        self.sign_in(3)
        url = '/project/2/stages'
        values = dict(number='1', revision='0', criteria_version=version, result='Полевой опыт', action='save')
        draft = self.post(url, data=values, headers={'X-M-Flow-Draft': '1'})
        self.assertEqual(draft.status_code, 409)
        self.assertIn('Критерии изменились', draft.json['error'])
        rejected = self.post(url, data=dict(values, action='submit', return_to='/next/project/2?stage=1'))
        self.assertEqual(rejected.status_code, 400)
        self.assertIn('Полевой опыт', rejected.text)
        self.assertIn('Метод измерения', rejected.text)
        self.assertIn('Ваш ввод не сохранён', rejected.text)
        with closing(self.module.get_db()) as db:
            self.assertIsNone(db.execute('SELECT 1 FROM project_stages WHERE project_id=2').fetchone())

    def test_quick_save_is_text_only_keeps_submission_history_and_rejects_stale_revisions(self):
        self.sign_in(3)
        url = '/project/2/stages'
        headers = {'X-M-Flow-Draft': '1'}
        draft = dict(number=1, revision='0', result='Старт', action='save')
        self.assertIn(self.client.post(url, data=draft, headers=headers).status_code, (400, 403))
        first = self.post(url, data=draft, headers=headers)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json['revision'], '1')
        self.assertNotIn('Старт', first.text)
        self.assertIn('no-store', first.headers['Cache-Control'])
        before = self.database_snapshot()
        for changes, status in ((dict(result='Старая версия'), 409),
                                (dict(revision='1', action='submit'), 400),
                                (dict(revision='1', result='a'*5001), 400),
                                (dict(revision='1', attachments=(BytesIO(b'nothing'), 'bad.txt')), 400)):
            response = self.post(url, data=dict(draft, **changes), headers=headers)
            self.assertEqual(response.status_code, status)
            self.assertIn('error', response.json)
        self.sign_in(1)
        self.assertEqual(self.post(url, data=draft, headers=headers).status_code, 400)
        self.sign_in(2)
        self.assertEqual(self.post(url, data=draft, headers=headers).status_code, 403)
        self.assertEqual(self.database_snapshot(), before)
        self.sign_in(3)
        next_save = self.post(url, data=dict(draft, revision='1', result='Изменено'), headers=headers)
        self.assertEqual(next_save.json['revision'], '2')
        self.assertIn('Изменено', self.client.get('/next/project/2').text)
        self.assertEqual(self.history_rows(2), [])
        self.assertEqual(self.post(url, data=dict(draft, revision='2', action='submit')).status_code, 302)
        self.assertEqual(len(self.history_rows(2)), 1)
        self.assertEqual(self.post(url, data=dict(draft, revision='3'), headers=headers).status_code, 409)

    def test_material_library_latest_files_notes_search_and_exact_submission_diff(self):
        self.history_stage(project=2, result='Проверили один <метод>.', attachments=[
            (BytesIO(b'Original'), 'Замеры.txt'), (BytesIO(b'Old'), 'Gone.bin')])
        self.sign_in(1)
        first = self.history_rows(2)[0]['id']
        with closing(self.module.get_db()) as conn:
            file_id = conn.execute('SELECT MIN(id) FROM submission_attachments WHERE history_id=?', (first,)).fetchone()[0]
        path = f'/project/2/attachments/{file_id}'
        ticket = re.search(r'name="ticket" value="([^"]+)', self.client.get(path + '/preview').text)[1]
        note = self.post(path + '/notes', data=dict(ticket=ticket, message='Единицы?', location='Таблица')).location
        self.history_stage(user=1, project=2, revision=1, action='return', teacher_comment='Добавь <сравнение>')
        self.history_stage(project=2, revision=2, result='Проверили два <метода>.', attachments=[
            (BytesIO(b'Updated'), 'Замеры.txt'), (BytesIO(b'New'), 'New.bin')])
        _, decision, last = self.history_rows(2)
        url = '/project/2/materials'
        compare = f'/project/2/history/compare/{last["id"]}'
        before = self.database_snapshot()
        for uid in (1, 3):
            self.sign_in(uid)
            page = self.client.get(url)
            self.assertEqual(page.status_code, 200)
            self.assertIn('no-store', page.headers['Cache-Control'])
            self.assertIn('New.bin', page.text)
            self.assertIn(compare, page.text)
            self.assertNotIn('Gone.bin', page.text)
            self.assertNotIn('Updated', page.text)
            self.assertIn('Gone.bin', self.client.get(url+'?scope=all').text)
            self.assertNotIn('New.bin', self.client.get(url+'?scope=notes').text)
            self.assertIn(note, self.client.get(url+'?scope=notes').text)
            query = self.client.get(url, query_string={'q':'заМЕРы', 'work':'stage-1', 'scope':'all'})
            self.assertEqual(query.text.count('class="library-item"'), 2)
            self.assertNotIn('Gone.bin', query.text)
            self.assertNotIn('Замеры.txt', self.client.get(url+'?work=stage-2').text)
            self.assertIn('Открыть запись', self.client.get('/next/project/2?tab=history').text)
            self.assertIn(compare, self.client.get('/project/2/history').text)
            page = self.client.get(compare)
            self.assertEqual(page.status_code, 200)
            for marked in ('<del>', '<ins>', 'Добавь &lt;сравнение&gt;', 'Изменён', 'Удалён', 'Добавлен', 'Изменений в файлах 3'):
                self.assertIn(marked, page.text)
            self.assertNotIn('<метод>', page.text)
            self.assertIn('no-store', page.headers['Cache-Control'])
            for other in (first, decision['id']):
                self.assertEqual(self.client.get(f'/project/2/history/compare/{other}').status_code, 404)
            for base in (decision['id'], last['id']):
                self.assertEqual(self.client.get(compare + f'?base={base}').status_code, 404)
            self.assertEqual(self.client.get(compare + '?base=oops').status_code, 400)
            self.assertEqual(self.client.get(compare.replace('/2/', '/1/')).status_code, 404)
            self.assertEqual(self.client.get(url+'?scope=bad').status_code, 400)
            self.assertEqual(self.client.get(url+'?work=stage-7').status_code, 400)
        self.sign_in(2)
        for endpoint in (compare, url):
            denied = self.client.get(endpoint)
            self.assertEqual(denied.status_code, 403)
            self.assertNotIn('Замеры.txt', denied.text)
        self.assertEqual(self.database_snapshot(), before)
        self.sign_in(1)
        with closing(self.module.get_db()) as conn:
            conn.execute('DELETE FROM project_members WHERE project_id=2 AND user_id=1')
            conn.commit()
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.get(compare).status_code, 403)
        self.assertEqual(self.client.get(path + '/preview').status_code, 404)

    def test_material_library_bounded_pages_and_non_adjacent_comparison(self):
        for i in range(4):
            self.history_stage(revision=i*2, result=f'Вариант {i+1}', attachments=[
                (BytesIO(b'contents'), f'Файл {i}-{n}.txt') for n in range(4)])
            if i < 3:
                self.history_stage(user=1, revision=i*2+1, action='return', teacher_comment=f'Вопрос {i+1}')
        entries = self.history_rows()
        url = '/project/1/materials?scope=all&work=stage-1'
        page = self.client.get(url).text
        self.assertEqual(page.count('class="library-item"'), 12)
        self.assertIn('page=2#files', page)
        self.assertNotIn('Файл 0-1', page)
        self.assertIn('Файл 0-1', self.client.get(url + '&page=2').text)
        self.assertIn('К первой странице', self.client.get(url + '&page=3').text)
        path = f'/project/1/history/compare/{entries[-1]["id"]}?base={entries[0]["id"]}'
        diff = self.client.get(path)
        self.assertEqual(diff.status_code, 200)
        comment = diff.text.split('<aside class="comparison-comment">')[1].split('</aside>')[0]
        self.assertIn('Вопрос 1', comment)
        self.assertNotIn('Вопрос 3', comment)
        self.assertIn('Файл 0-1', diff.text)
        self.assertIn('Файл 3-1', diff.text)
        self.assertNotIn('Файл 2-1', diff.text)
        self.history_stage(user=1, revision=7, action='return', teacher_comment='Последняя правка')
        self.history_stage(revision=8, result='Убрали файлы')
        self.assertIn('В последней сдаче материалов нет', self.client.get('/project/1/materials').text)

    def test_file_note_permissions_retries_and_resolution_in_new_attempt(self):
        project = '/project/2'
        self.history_stage(project=2, result='First', attachments=[(BytesIO(b'Original'), 'first.txt')])
        self.sign_in(1)
        history = self.client.get(project + '/history').text
        url = re.search(r'href="(/project/2/attachments/[0-9]+)">first.txt', history)[1]
        ticket = re.search(r'name="ticket" value="([^"]+)', self.client.get(url + '/preview').text)[1]
        form = dict(ticket=ticket, message='Specify units', location='Axis')
        self.assertEqual(self.client.post(url + '/notes', data=form).status_code, 400)
        for user, status in ((3, 403), (2, 404), (1, 302)):
            self.sign_in(user)
            self.assertEqual(self.post(url + '/notes', data=form).status_code, status)
        target = self.post(url + '/notes', data=form).location
        note = target.split('#note-')[1]
        resolve = dict(action='resolve', note=note)
        self.assertEqual(self.post(url + '/notes', data=resolve).status_code, 400)
        self.history_stage(user=1, project=2, revision=1, action='return', teacher_comment='Revise')
        self.history_stage(project=2, revision=2, result='Second, without files')
        self.assertIn(target, self.client.get('/notifications').text)
        self.sign_in(1)
        center = '/teacher/review?work=stage-2-1'
        page = self.client.get(center).text
        self.assertIn('Открытые замечания к файлам · 1', page)
        self.assertIn(target, page)
        self.history_stage(user=1, project=2, revision=3, action='return', teacher_comment='Attach revision')
        self.sign_in(3)
        editor = self.client.get('/next/project/2?stage=1')
        self.assertEqual(editor.status_code, 200)
        for text in ('Что исправить в файлах', 'Specify units', 'first.txt', 'сдача №1', target):
            self.assertIn(text, editor.text)
        self.sign_in(2)
        self.assertNotIn(target, self.client.get('/next/project/2?stage=1').text)
        self.history_stage(project=2, revision=4, result='Third', attachments=[(BytesIO(b'Revised'), 'second.txt')])
        self.sign_in(1)
        history = self.client.get(project + '/history').text
        newer = re.search(r'href="(/project/2/attachments/[0-9]+)">second.txt', history)[1]
        self.assertIn('Specify units', self.client.get(newer + '/preview').text)
        self.assertEqual(self.post(newer + '/notes', data=form).status_code, 400)
        for _ in range(2):
            self.assertEqual(self.post(newer + '/notes', data=resolve).status_code, 302)
        self.assertNotIn('Открытые замечания к файлам', self.client.get(center).text)
        with closing(self.module.get_db()) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM material_notes').fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM notifications WHERE event_key LIKE 'stage:material:%'").fetchone()[0], 2)

    def history_rows(self, project=1):
        with closing(self.module.get_db()) as conn:
            return [dict(row) for row in conn.execute('SELECT * FROM work_history WHERE project_id=? ORDER BY id', (project,))]

    def history_stage(self, user=3, revision=0, action='submit', number=1, project=1, **fields):
        self.sign_in(user)
        return self.post(f'/project/{project}/stages', data=dict(
            number=str(number), revision=str(revision), action=action, **fields))

    def test_submission_attachments_keep_original_versions_and_require_current_access(self):
        initial = b'<script>example</script>'
        revised = b'<p>Revised document</p>'
        self.assertEqual(self.history_stage(project=2, result='First version', attachments=[
            (BytesIO(initial), 'Отчёт.html'), (BytesIO(b'Old material'), 'extra.bin'),
        ]).status_code, 302)
        self.sign_in(1)
        center = '/teacher/review?work=stage-2-1'
        first_page = self.client.get(center).text
        first = re.search(r'href="(/project/2/attachments/[0-9]+)">Отчёт.html', first_page)[1]
        preview = first + '/preview'
        self.assertIn(preview, first_page)
        viewed = self.client.get(preview)
        self.assertEqual(viewed.status_code, 200)
        self.assertIn('&lt;script&gt;example&lt;/script&gt;', viewed.text)
        self.assertIn('no-store', viewed.headers['Cache-Control'])
        response = self.client.get(first)
        self.assertEqual(response.data, initial)
        self.assertEqual(response.mimetype, 'application/octet-stream')
        self.assertIn('attachment;', response.headers['Content-Disposition'])
        self.assertIn('no-store', response.headers['Cache-Control'])
        self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(self.client.get(first.replace('/project/2/', '/project/1/')).status_code, 404)
        self.assertEqual(self.client.get(preview.replace('/project/2/', '/project/1/')).status_code, 404)
        self.assertEqual(self.center_decide('stage-2-1', action='return', comment='Add evidence').status_code, 302)
        self.assertEqual(self.history_stage(project=2, revision=2, result='Second version', attachments=[
            (BytesIO(revised), 'Отчёт.html'), (BytesIO(b'New material'), 'diagram.pdf'),
        ]).status_code, 302)
        history = self.client.get('/project/2/history?work=stage-1').text
        self.assertIn('Отчёт.html', history)
        self.assertIn('diagram.pdf', history)
        self.assertIn(first, history)
        self.sign_in(1)
        page = self.client.get(center).text
        for label in ('Удалён', 'Добавлен', 'Изменён'):
            self.assertIn(label, page)
        links = re.findall(r'href="(/project/2/attachments/[0-9]+)">Отчёт.html', page)
        self.assertEqual([self.client.get(path).data for path in links], [initial, revised])
        self.sign_in(2)
        self.assertEqual(self.client.get(first).status_code, 404)
        self.assertEqual(self.client.get(preview).status_code, 404)
        with closing(self.module.get_db()) as conn:
            conn.execute('DELETE FROM project_members WHERE project_id=2 AND user_id=1')
            conn.commit()
        self.sign_in(1)
        self.assertEqual(self.client.get(first).status_code, 404)
        self.assertEqual(self.client.get(preview).status_code, 404)

    def test_owner_previews_exact_pdf_and_recovers_from_invalid_file(self):
        from test_rich_attachment_text import text_pdf
        self.history_stage(project=2, result='Report', attachments=[
            (BytesIO(text_pdf('Student work')), 'paper.pdf'), (BytesIO(b'broken'), 'scan.png')])
        history = self.client.get('/project/2/history').text
        for name, label in [('paper.pdf', 'data:image/jpeg;base64,'), ('scan.png', 'Можно скачать оригинал')]:
            url = re.search(r'href="(/project/2/attachments/[0-9]+)">' + re.escape(name), history)[1]
            view = self.client.get(url + '/preview')
            self.assertIn(label, view.text)
            self.assertIn('Скачать оригинал', view.text)

    def test_submission_attachments_validation_and_rollback(self):
        def uploads(content, filename='result.bin'):
            return [(BytesIO(content), filename)]

        for files in (uploads(b'x', '../result.bin'), uploads(b'x' * (FILE_SIZE + 1)),
                      uploads(b''), uploads(b'x', 'RESULT.BIN') + uploads(b'y')):
            response = self.history_stage(result='Ignored files', attachments=files)
            self.assertEqual(response.status_code, 400)
            self.assertEqual(self.history_rows(), [])
        with patch('project_stages.save_attachments', side_effect=ValueError('Simulated save failure')):
            response = self.history_stage(result='Still a draft', attachments=uploads(b'valid'))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.history_rows(), [])
        self.assertEqual(self.history_stage(action='save', result='Save draft', attachments=uploads(b'draft')).status_code, 302)
        self.assertEqual(self.history_rows(), [])
        self.assertEqual(self.history_stage(result='Stale tab', attachments=uploads(b'stale')).status_code, 400)
        # A valid file over the 1 MiB default request limit is accepted only by the submission form.
        self.assertEqual(self.history_stage(revision=1, result='With file', attachments=uploads(b'a' * FILE_SIZE)).status_code, 302)

    def test_history_stage_drafts_resubmission_and_decisions_keep_exact_versions(self):
        for revision in range(2):
            self.assertEqual(self.history_stage(revision=revision, action='save', result=f'Draft {revision}').status_code, 302)
        self.assertEqual(self.history_rows(), [])
        self.assertEqual(self.history_stage(revision=2, result='First submission').status_code, 302)
        self.assertEqual(self.history_stage(user=1, revision=3, action='return', teacher_comment='Explain the goal').status_code, 302)
        self.assertEqual(self.history_stage(revision=4, action='save', result='Edited draft').status_code, 302)
        self.assertEqual(self.history_stage(revision=5, result='Second submission').status_code, 302)
        self.assertEqual(self.history_stage(user=1, revision=6, action='accept', teacher_comment='Now clear').status_code, 302)
        rows = self.history_rows()
        self.assertEqual([(r['event'], r['attempt'], r['revision']) for r in rows],
                         [('submit',1,3), ('return',1,4), ('submit',2,6), ('accept',2,7)])
        self.assertEqual([r['result'] for r in rows], ['First submission'] * 2 + ['Second submission'] * 2)
        self.assertEqual([r['comment'] for r in rows], ['', 'Explain the goal', '', 'Now clear'])
        self.assertEqual([r['actor_name'] for r in rows], ['student-one', 'teacher-one'] * 2)
        self.assertEqual(rows[2]['reviewer_id'], None)
        self.assertTrue(all(r['recorded_at'] for r in rows))
        page = self.client.get('/project/1/history').text
        self.assertIn('Отправка №2', page)
        self.assertNotIn('Edited draft', page)
        self.assertNotIn('Состояние до включения истории</h2>', page)

    def test_history_documentation_and_defense_keep_original_links(self):
        with closing(self.module.get_db()) as conn:
            conn.executemany("INSERT INTO project_stages(project_id,number,state,result) VALUES(1,?,'done','Old stage')", [(n,) for n in range(1,5)])
            conn.commit()
        self.history_stage(number=5, result='Documentation v1', presentation_url='https://example.com/slides-one')
        self.history_stage(user=1, number=5, revision=1, action='return', teacher_comment='Add sources')
        self.history_stage(number=5, revision=2, result='Documentation v2', presentation_url='https://example.com/slides-two')
        self.history_stage(user=1, number=5, revision=3, action='accept')
        self.assertEqual(self.defense_post(description='Speech one', url='https://example.com/video-one').status_code, 302)
        self.defense_post(user_id=1, revision=1, action='return', comment='Improve sound')
        self.defense_post(revision=2, action='save', description='Draft speech', url='https://example.com/draft')
        self.defense_post(revision=3, description='Speech two', url='https://example.com/video-two')
        self.defense_post(user_id=1, revision=4, action='accept')
        rows = self.history_rows()
        self.assertEqual(len(rows), 8)
        self.assertEqual([r['resource_url'] for r in rows],
            ['https://example.com/slides-one'] * 2 + ['https://example.com/slides-two'] * 2 +
            ['https://example.com/video-one'] * 2 + ['https://example.com/video-two'] * 2)
        self.assertEqual([r['attempt'] for r in rows], [1,1,2,2] * 2)
        page = self.client.get('/project/1/history?work=defense').text
        self.assertNotIn('Documentation v1', page)
        self.assertNotIn('Draft speech', page)
        self.assertIn('Speech one', page)
        self.assertIn('Improve sound', page)
        self.assertIn('Принято без комментария.', page)
        self.assertIn('/project/1/history?work=stage-5', self.client.get('/project/1/stages').text)
        self.assertIn('/project/1/history?work=defense', self.client.get('/project/1/defense').text)
        self.assertIn('/project/1/history', self.client.get('/project/1').text)

    def test_history_legacy_read_is_honest_and_first_change_preserves_baseline(self):
        with closing(self.module.get_db()) as conn:
            conn.execute("""INSERT INTO project_stages(project_id,number,state,result,teacher_comment,submitted_by,reviewed_by,revision,updated_at)
                VALUES(1,1,'progress','Old edited draft','Old return',3,1,4,'2026-10-18 10:00:00')""")
            conn.execute("""INSERT INTO project_defenses(project_id,description,state,revision)
                VALUES(1,'Old defense draft','draft',2)""")
            conn.commit()
        self.sign_in(3)
        before = self.database_snapshot()
        from work_history import initialize_history
        with closing(self.module.get_db()) as conn:
            initialize_history(conn)
            initialize_history(conn)
            conn.commit()
        for _ in range(2):
            page = self.client.get('/project/1/history').text
            self.assertIn('Old edited draft', page)
            self.assertIn('Точная дата отправки и содержание прошлых попыток неизвестны', page)
            self.assertIn('18.10.2026 13:00 МСК', page)
            self.assertEqual(page.count('data-history-event="legacy"'), 2)
        self.assertEqual(self.database_snapshot(), before)
        self.assertEqual(self.history_stage(revision=4, action='save', result='New draft').status_code, 302)
        self.history_stage(revision=5, result='First tracked submission')
        rows = self.history_rows()
        self.assertEqual([(r['event'],r['attempt'],r['revision']) for r in rows], [('legacy',0,4), ('submit',1,6)])
        self.assertEqual(rows[0]['result'], 'Old edited draft')
        self.assertEqual(rows[0]['reviewer_name'], 'teacher-one')
        self.assertEqual(rows[0]['source_updated_at'], '2026-10-18 10:00:00')
        self.assertEqual(self.client.get('/project/1/history').text.count('data-history-event="legacy"'), 2)
        self.defense_post(revision=2, description='New speech')
        self.assertEqual([r['event'] for r in self.history_rows() if r['kind']=='defense'], ['legacy', 'submit'])

    def test_history_stale_invalid_csrf_and_failed_transactions_write_nothing(self):
        self.sign_in(3)
        before = self.database_snapshot()
        for path, data in (('/project/1/stages',dict(number='1',revision='0',action='submit',result='')),
                           ('/project/1/defense',dict(revision='0',action='submit',video_url='javascript:alert(1)'))):
            self.assertEqual(self.post(path, data=dict(data)).status_code, 400)
            data['result'] = 'Valid result'
            self.assertEqual(self.client.post(path, data=data).status_code, 400)
        self.assertEqual(self.database_snapshot(), before)
        for module, call in (('project_stages', lambda: self.history_stage(result='Rollback stage')),
                             ('video_defense', lambda: self.defense_post())):
            with patch(module + '.record_change', side_effect=RuntimeError('Synthetic history failure')):
                with self.assertRaises(RuntimeError):
                    call()
            self.assertEqual(self.database_snapshot(), before)
            with patch(module + '.notify_project', side_effect=RuntimeError('Synthetic notification failure')):
                with self.assertRaises(RuntimeError):
                    call()
            self.assertEqual(self.database_snapshot(), before)
        self.history_stage(result='Only once')
        before = self.database_snapshot()
        self.assertEqual(self.history_stage(result='Duplicate').status_code, 400)
        self.assertEqual(self.database_snapshot(), before)
        self.defense_post()
        before = self.database_snapshot()
        self.assertEqual(self.defense_post().status_code, 400)
        self.assertEqual(self.database_snapshot(), before)

    def test_history_access_role_changes_names_and_personal_grade_privacy(self):
        self.history_stage(project=2, result='Private submission')
        self.history_stage(user=1, project=2, revision=1, action='accept', teacher_comment='Original teacher decision')
        with closing(self.module.get_db()) as conn:
            conn.execute("UPDATE users SET username='Renamed teacher' WHERE id=1")
            conn.commit()
        code = self.supervision_code()
        self.assertEqual(self.supervision_request(code).status_code, 302)
        self.assertEqual(self.supervision_reply(2).status_code, 302)
        self.assertEqual(self.supervision_reply(1).status_code, 302)
        self.seed_result_grade(project=2, note='PRIVATE-GRADE-SECRET')
        for uid, expected in ((1,403), (2,200), (3,200)):
            self.sign_in(uid)
            page = self.client.get('/project/2/history')
            self.assertEqual(page.status_code, expected)
            if expected == 200:
                self.assertIn('teacher-one', page.text)
                self.assertIn('Original teacher decision', page.text)
                self.assertNotIn('PRIVATE-GRADE-SECRET', page.text)
        self.add_candidate()
        self.sign_in(4)
        before = self.database_snapshot()
        for suffix in ('', '?work=stage-1', '?work=defense&page=2'):
            page = self.client.get('/project/2/history' + suffix)
            self.assertEqual(page.status_code, 403)
            self.assertNotIn('Private submission', page.text)
        self.assertEqual(self.database_snapshot(), before)
        with self.client.session_transaction() as session:
            session.clear()
        self.assertEqual(self.client.get('/project/2/history').status_code, 302)

    def test_history_pagination_filters_escaping_and_read_only_contract(self):
        from work_history import PAGE_SIZE
        self.history_stage(result='<script>unsafe()</script>')
        for index in range(7):
            self.history_stage(user=1, revision=2*index+1, action='return', teacher_comment=f'Fix {index}')
            self.history_stage(revision=2*index+2, result=f'Version {index}')
        self.defense_post(description='Defense only')
        self.sign_in(3)
        before = self.database_snapshot()
        for suffix, count in (('?work=stage-1',PAGE_SIZE), ('?work=stage-1&page=2',3), ('?work=stage-1&page=999',3), ('?work=stage-5',0)):
            page = self.client.get('/project/1/history' + suffix)
            self.assertEqual(page.status_code, 200)
            self.assertEqual(page.text.count('data-history-event='), count)
            self.assertNotIn('Defense only', page.text)
        older = self.client.get('/project/1/history?work=stage-1&page=2').text
        self.assertIn('&lt;script&gt;unsafe()', older)
        self.assertNotIn('<script>unsafe()', older)
        for suffix in ('?work=unknown','?work=stage-9','?page=0','?page=-1','?page=abc','?page=999999999999'):
            self.assertEqual(self.client.get('/project/1/history' + suffix).status_code, 400)
        self.assertEqual(self.post('/project/1/history', data={'action':'delete'}).status_code, 405)
        self.assertEqual(self.database_snapshot(), before)
        self.assertEqual(len(self.history_rows()), 16)

    def test_history_invalid_legacy_links_are_not_executable(self):
        with closing(self.module.get_db()) as conn:
            conn.execute("""INSERT INTO project_defenses(project_id,state,video_url,description)
                VALUES(1,'draft','javascript:alert(1)','<img src=x onerror=alert(1)>')""")
            conn.commit()
        self.sign_in(3)
        before = self.database_snapshot()
        page = self.client.get('/project/1/history').text
        self.assertIn('переход отключён', page)
        self.assertIn('&lt;img src=x', page)
        self.assertNotIn('href="javascript:', page)
        self.assertEqual(self.database_snapshot(), before)
