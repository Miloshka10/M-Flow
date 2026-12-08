"""Evaluate the application pipeline on the same synthetic submissions per model."""
import argparse
from dataclasses import dataclass
from http.client import HTTPConnection
from io import BytesIO
import json
import os
import re
from pathlib import Path
from statistics import median
import sys
from time import perf_counter
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from attachment_text import review_passages
from submission_analysis import AnalysisUnavailable, CLOUD_MODEL, analyze
from test_rich_attachment_text import scanned_work, text_pdf, workbook


@dataclass(frozen=True)
class Case:
    name: str
    goal: str
    description: str
    files: tuple
    expected: dict
    absent: tuple = ()


def presentation(conclusion):
    stream = BytesIO()
    with ZipFile(stream, 'w') as archive:
        for i in range(1, 9):
            text = conclusion if i == 8 else 'План исследования и описание оборудования. ' * 24
            archive.writestr(f'ppt/slides/slide{i}.xml',
                             f'<p xmlns="http://schemas.openxmlformats.org/drawingml/2006/main"><t>{text}</t></p>')
    return stream.getvalue()


def cases(use_ocr):
    pdf = text_pdf('Three sensor readings: 20.1, 20.2, 20.3 Celsius.')
    sheet = workbook('<row><c r="A1" t="inlineStr"><is><t>Кабинет 12</t></is></c>'
                     '<c r="B1"><v>23.4</v></c><c r="C1"><v>24.7</v></c></row>')
    result = [
        Case('pdf', 'Проверьте наличие трёх показаний датчика.', 'Числа в отчёте.',
             ((1, 'report.pdf', pdf),), {1: ('20.1', '20.2', '20.3')}),
        Case('xlsx', 'Проверьте название кабинета и два замера.', 'Замеры в таблице.',
             ((2, 'measurements.xlsx', sheet),), {2: ('Кабинет 12', '23.4', '24.7')}),
        Case('missing', 'Найдите числовое значение погрешности прибора и единицу измерения.',
             'Замеры в отчёте. Сведения о приборе не включены.', ((1, 'report.pdf', pdf),), {},
             ('погрешност',)),
        Case('mixed', 'Найдите три показания датчика из отчёта и два замера кабинета 12 из таблицы.',
             'Отправил оба документа.', ((1, 'report.pdf', pdf), (2, 'measurements.xlsx', sheet)),
             {1: ('20.1', '20.2', '20.3'), 2: ('23.4', '24.7')}),
        Case('final-slide', 'Найдите среднюю температуру в итогах.', 'Презентация приложена.',
             ((1, 'защита.pptx', presentation('Средняя температура воды: 22 °C.')),),
             {1: ('22 °C',)}),
        Case('removed-evidence', 'Подтвердите среднюю температуру воды.', 'Результаты в презентации.',
             ((1, 'защита.pptx', presentation('Измерения ещё предстоят.')),), {}, ('температур',)),
        Case('late-text', 'Проверьте вывод о массе образца.', 'Полный протокол.',
             ((1, 'protocol.txt', (('Подготовка оборудования. ' * 150) + 'Масса образца: 346 г.').encode()),),
             {1: ('346 г',)}),
        Case('wrong-file', 'Найдите результат итогового опыта в final.txt. Черновик исключён.',
             'Прикреплены обе версии.', ((1, 'draft.txt', 'Масса 82 г'.encode()),
             (2, 'final.txt', 'Масса 96 г'.encode())), {2: ('96 г',)}),
        Case('empty', 'Проверьте число участников опроса.', 'Прикрепил анкету.',
             ((1, 'survey.txt', b''),), {}, ('участник',)),
        Case('description-only', 'Проверьте длину маршрута в описании.', 'Длина маршрута 18 км.',
             (), {None: ('18 км',)}),
    ]
    if use_ocr:
        result.extend(Case(f'ocr-{kind.lower()}', 'Проверьте наличие трёх чисел на скане.',
                           'Замеры на скане.', ((3, f'scan.{kind.lower()}', scanned_work(kind)),),
                           {3: ('21.4', '22.5', '23.6')}) for kind in ('PNG', 'PDF'))
    return result


def contains_fact(quote, fact):
    # A reading of 120.10 does not prove a reading of 20.1.
    pattern = r'(?<!\w)' + re.escape(fact) + r'(?!\w)'
    return re.search(pattern, quote, re.IGNORECASE) is not None


def score(case, report):
    checks = [item for item in report['checks'] if item['status'] in {'found', 'partial'}]
    matched = sum(
        any(item['attachment'] == file_id and contains_fact(item['quote'], token) for item in checks)
        for file_id, tokens in case.expected.items() for token in tokens)
    # In a pure negative fixture *any* affirmative check is unsupported,
    # even when the model paraphrases the criterion.
    false_support = (len(checks) if not case.expected else
                     sum(item['attachment'] not in case.expected for item in checks))
    flagged = sum(any(token in item['criterion'].casefold() for item in report['checks'] if item['status'] == 'missing')
                  for token in case.absent)
    return dict(matched=matched, false_support=false_support, missing_flagged=flagged,
                files=report['files'], checks=report['checks'])


def check_sources(case):
    sources = {None: [case.description[:3000]]}
    for file_id, name, content in case.files:
        passages, _ = review_passages(name, content, [case.goal])
        sources[file_id] = [text for _, text in passages]
    missing = [token for source, tokens in case.expected.items() for token in tokens
               if not any(contains_fact(text, token) for text in sources.get(source, []))]
    return missing


def release_model(port, model):
    # Start each model independently even if GPU memory only holds one runner.
    connection = HTTPConnection('127.0.0.1', port, timeout=10)
    try:
        connection.request('POST', '/api/generate', json.dumps(dict(model=model, keep_alive=0)),
                           {'Content-Type': 'application/json'})
        with connection.getresponse() as response:
            response.read()
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('models', nargs='*', help='Installed Ollama models or the configured cloud review model')
    parser.add_argument('--check-sources', action='store_true', help='Check fixture evidence without calling a model')
    parser.add_argument('--ocr', action='store_true', help='Include PNG and scanned PDF')
    parser.add_argument('--repeat', type=int, default=1)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error('--repeat must be positive')
    if not args.models and not args.check_sources:
        parser.error('specify models or --check-sources')
    port = int(os.environ.get('M_FLOW_OLLAMA_PORT', '11434'))
    samples = cases(args.ocr)
    failed = False
    if args.check_sources:
        for case in samples:
            missing = check_sources(case)
            print(json.dumps(dict(case=case.name, missing_source_tokens=missing)))
            failed |= bool(missing)
        if failed:
            return 1
    for model in args.models:
        results = []
        for repeat in range(args.repeat):
            for case in samples:
                started = perf_counter()
                sample = dict(model=model, case=case.name, run=repeat + 1,
                              expected=sum(map(len, case.expected.values())), absent=len(case.absent))
                try:
                    report = analyze(model, dict(result=case.description, teacher_comment=''), case.files,
                                     'Проведение исследования', '', dict(title=case.name, goal=case.goal, materials=''),
                                     stage_criteria=(case.goal,) if case.absent else ())
                    sample.update(score(case, report))
                    passed = (sample['matched'] == sample['expected'] and not sample['false_support']
                              and sample['missing_flagged'] == sample['absent'])
                    sample['passed'] = passed
                    failed |= not passed
                except AnalysisUnavailable as error:
                    failed = True
                    sample['error'] = str(error)
                sample['seconds'] = round(perf_counter() - started, 2)
                results.append(sample)
                print(json.dumps(sample), flush=True)
        print(json.dumps(dict(model=model, matched=sum(item.get('matched', 0) for item in results),
                              expected=sum(item['expected'] for item in results),
                              false_support=sum(item.get('false_support', 0) for item in results),
                              missing_flagged=sum(item.get('missing_flagged', 0) for item in results),
                              absent=sum(item['absent'] for item in results),
                              errors=sum('error' in item for item in results),
                              passed=sum(bool(item.get('passed')) for item in results),
                              cases=len(results),
                              median_seconds=round(median(item['seconds'] for item in results if 'error' not in item), 2)
                              if any('error' not in item for item in results) else None)), flush=True)
        if model == CLOUD_MODEL:
            continue
        try:
            release_model(port, model)
        except OSError:
            pass
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
