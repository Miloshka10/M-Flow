from io import BytesIO
import json
from unittest import TestCase
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

from attachment_text import EXCERPT_SIZE, extract_excerpt, review_passages
import submission_analysis


def document(text):
    buffer = BytesIO()
    with ZipFile(buffer, 'w') as archive:
        archive.writestr('word/document.xml', text)
    return buffer.getvalue()


class SubmissionAnalysisTests(TestCase):
    def test_conflict_requires_two_verified_excerpts_and_preserves_their_locations(self):
        sources = [dict(id='pdf', text='Среднее: 25 °C', label='Итоги.pdf', attachment=1, page=2, location='Страница 2'),
                   dict(id='sheet', text='A1: 20 | B1: 22 | C1: 24', label='Замеры.xlsx', attachment=2,
                        location='Лист «Замеры»')]
        pair = dict(criterion='Среднее', status='conflict', source='pdf', quote='25 °C',
                    other_source='sheet', other_quote=sources[1]['text'])
        payload = dict(summary='Сверьте среднее', checks=[pair], suggestions=[], question='Как получено <25>?')
        report = submission_analysis.normalize_report(payload, sources)
        report.update(model='test', created_at='2026-12-11', files=[], limited=True, recommendation='Сверьте замеры.')
        html = submission_analysis.render_report(7, report, editable_comment=True)
        for expected in ('Возможное расхождение', 'preview?page=2', 'Лист «Замеры»', 'Как получено &lt;25&gt;?',
                         'Материалы прочитаны частично', 'data-use-suggestion', 'data-suggestion-status'):
            self.assertIn(expected, html)
        for other_source, other_quote in [('sheet', '100'), ('unknown', '25 °C'), ('pdf', '25 °C')]:
            with self.subTest(other_source=other_source, other_quote=other_quote):
                pair.update(other_source=other_source, other_quote=other_quote)
                check = submission_analysis.normalize_report(payload, sources)['checks'][0]
                self.assertEqual(check['status'], 'missing')
                self.assertFalse(check['quote'])
                self.assertNotIn('other', check)

    def test_model_receives_excerpts_and_links_only_verified_quotes(self):
        raw = document('''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
            <w:body><w:p><w:r><w:t>Датчик А: 20,1 °C</w:t></w:r></w:p></w:body></w:document>''')
        reply = dict(summary='В документе есть замер', suggestions=['Сверить значения'],
                     checks=[dict(criterion='Измерение', status='found', source='file-16', quote='20,1 °C'),
                             dict(criterion='Другой датчик', status='found', source='description', quote='20,1 °C'),
                             dict(criterion='Заявленный вывод', status='found', source='http://note', quote='опыт')])
        response = MagicMock(status=200)
        response.__enter__.return_value = response
        response.read.return_value = json.dumps({'message': {'content': json.dumps(reply)}}).encode()
        with patch.dict('os.environ', {'M_FLOW_OLLAMA_PORT': '11435'}), patch.object(submission_analysis, 'HTTPConnection') as transport:
            transport.return_value.getresponse.return_value = response
            report = submission_analysis.analyze(
                'qwen3:8b', {'result': 'Провели опыт', 'teacher_comment': ''},
                [(16, 'report.docx', raw), (17, 'plan.dwg', b'raw')], 'Этап', 'Проверить замеры', None)
        transport.assert_called_once_with('127.0.0.1', 11435, timeout=80)
        method, route, request_body, _ = transport.return_value.request.call_args.args
        self.assertEqual((method, route), ('POST', '/api/chat'))
        model_data = json.loads(json.loads(request_body)['messages'][1]['content'])
        self.assertEqual([row['id'] for row in model_data['sources']], ['file-16', 'description'])
        self.assertEqual([item['status'] for item in report['checks']], ['found', 'missing', 'missing'])
        self.assertEqual(report['checks'][0]['attachment'], 16)
        self.assertIn('для скачивания', report['files'][1]['coverage'])
        self.assertIn('откройте оригиналы', report['recommendation'])

    def test_long_presentation_quotes_the_final_slide_in_presentation_order(self):
        def slides(last):
            data = BytesIO()
            with ZipFile(data, 'w') as archive:
                order = [2, 3, 4, 5, 6, 7, 8, 1]
                archive.writestr('ppt/presentation.xml', '<presentation xmlns:r="urn:rel"><sldIdLst>'
                                 + ''.join(f'<sldId r:id="r{i}"/>' for i in order) + '</sldIdLst></presentation>')
                archive.writestr('ppt/_rels/presentation.xml.rels', '<Relationships>'
                                 + ''.join(f'<R Id="r{i}" Type="urn:/slide" Target="slides/slide{i}.xml"/>'
                                           for i in order) + '</Relationships>')
                for i in order:
                    text = last if i == 1 else 'Введение в проект. ' * 35
                    archive.writestr(f'ppt/slides/slide{i}.xml', '<p xmlns="http://schemas.openxmlformats.org/drawingml/2006/main">'
                                     f'<t>{text}</t></p>')
            return data.getvalue()

        for evidence in ('Температура воды 22 °C', 'Материалы приложены'):
            sources, coverage = review_passages('замеры.pptx', slides(evidence), ['Температура воды'])
            self.assertLessEqual(sum(len(value) for _, value in sources), EXCERPT_SIZE)
            self.assertIn('фрагменты', coverage)
            self.assertEqual(any('22 °C' in text for _, text in sources), '22 °C' in evidence)
            if '22 °C' in evidence:
                self.assertIn(('Слайд 8', evidence), sources)

    def test_pdf_citation_opens_the_page_that_supplied_the_verified_quote(self):
        sources = [dict(id='file-2-2', label='table.pdf', page=6, location='Страница 6',
                        attachment=2, text='Среднее: 22 °C')]
        check = dict(criterion='Результат', status='found', source='file-2-2', quote='22 °C')
        payload = dict(summary='Есть результат', suggestions=[], checks=[check])
        report = submission_analysis.normalize_report(payload, sources)
        report.update(model='test', created_at='2026-12-07', files=[], recommendation='Сверьте результат.')
        self.assertIn('href="/project/1/attachments/2/preview?page=6"', submission_analysis.render_report(1, report))
        check['quote'] = '40 °C'
        missing = submission_analysis.normalize_report(payload, sources)['checks'][0]
        self.assertEqual(missing['status'], 'missing')
        self.assertIsNone(missing['page'])

    def test_explicit_criteria_keep_teacher_order_and_ambiguous_checks_require_review(self):
        titles = ('Масса', 'Длина', 'Погрешность', 'Температура')
        def check(title):
            return dict(criterion=title, status='found', source='description', quote='22')
        payload = dict(summary='Сводка', suggestions=[], checks=[
            check('длина'), check('масса'), check('масса'), check('посторонний критерий')])
        report = submission_analysis.normalize_report(payload,
            [dict(id='description', label='Описание', text='22')], stage_criteria=titles)
        self.assertEqual([row['criterion'] for row in report['checks']], list(titles))
        self.assertEqual([row['status'] for row in report['checks']], ['missing', 'found', 'missing', 'missing'])
        self.assertEqual([row['quote'] for row in report['checks']], ['', '22', '', ''])

    def test_cloud_review_uses_teacher_request_and_checks_citations(self):
        reply = dict(summary='Есть результат', suggestions=[], checks=[
            dict(criterion='Замер', source='description', quote='22 °C', status='found')])
        response = MagicMock(status=200)
        response.__enter__.return_value = response
        response.read.return_value = json.dumps({'choices': [{'message': {'content': json.dumps(reply)}}]}).encode()
        with patch.dict('os.environ', {'M_FLOW_REVIEW_PROVIDER': 'groq', 'M_FLOW_GROQ_API_KEY': 'test'}, clear=True), patch.object(submission_analysis, 'HTTPSConnection') as transport:
            transport.return_value.getresponse.return_value = response
            self.assertFalse(submission_analysis.configured_model())
            report = submission_analysis.analyze(submission_analysis.review_model(),
                {'result': '22 °C', 'teacher_comment': ''}, [(5, 'private-name.txt', b'abc')], 'Тема', 'Проверить замер', None)
            self.assertNotIn('private-name', str(json.loads(transport.return_value.request.call_args.args[2])))
            self.assertEqual(report['files'][0]['characters'], 3)
            self.assertEqual(report['checks'][0]['status'], 'found')
            self.assertEqual(json.loads(transport.return_value.request.call_args.args[2])['model'], 'openai/gpt-oss-120b')
            response.status = 429
            with self.assertRaises(submission_analysis.AnalysisUnavailable):
                submission_analysis.analyze(submission_analysis.review_model(),
                    {'result': '', 'teacher_comment': ''}, [], 'Тема', '', None)
            self.assertEqual(transport.return_value.close.call_count, 2)

    def test_unreadable_office_content_and_large_text_are_reported(self):
        samples = [
            ('report.docx', document('<!DOCTYPE w [<!ENTITY x SYSTEM "file:///private">]><w>&x;</w>')),
            ('report.txt', b'a\0b'),
            ('broken.pptx', b'invalid'),
        ]
        for name, raw in samples:
            with self.subTest(name=name):
                self.assertEqual(extract_excerpt(name, raw)[0], '')
        excerpt, status = extract_excerpt('large.csv', b'x' * 1600)
        self.assertEqual(len(excerpt), 1200)
        self.assertIn('фрагмент', status)
