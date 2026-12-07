"""Read bounded text from classroom files without opening external resources."""
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
from zlib import error as ZipDataError

OFFICE = frozenset({'docx', 'pptx'})
PLAIN = frozenset('txt md csv tsv py js ts jsx tsx html css json xml sql java c h cpp ino'.split())
RICH = frozenset({'pdf', 'xlsx', 'png', 'jpg', 'jpeg', 'webp', 'tif', 'tiff'})
SUPPORTED_EXTENSIONS = OFFICE | PLAIN | RICH
FULL_TEXT = 'Текст прочитан'
EXCERPT_SIZE = 1200
XML_LIMIT = 768 * 1024
SLIDE = re.compile(r'ppt/slides/slide([1-9][0-9]{0,2})\.xml\Z')
WORD = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
DRAWING = '{http://schemas.openxmlformats.org/drawingml/2006/main}'


def extension(filename):
    return PurePosixPath(filename).suffix.lower().lstrip('.')


def safe_xml(xml):
    if b'\0' in xml or re.search(rb'<!\s*(DOCTYPE|ENTITY)\b', xml, re.I):
        raise ValueError('Неподдерживаемая структура документа.')
    return ElementTree.fromstring(xml.decode('utf-8-sig'))


def ordered_slides(archive, members):
    # Number slides by the presentation order. Editors can reorder slides without renaming them.
    names = archive.namelist()
    if 'ppt/presentation.xml' not in names and 'ppt/_rels/presentation.xml.rels' not in names:
        return sorted(members, key=lambda item: int(SLIDE.fullmatch(item.filename)[1]))
    parts = ('ppt/presentation.xml', 'ppt/_rels/presentation.xml.rels')
    if any(names.count(part) != 1 or archive.getinfo(part).file_size > XML_LIMIT for part in parts):
        raise ValueError('Некорректный порядок слайдов.')
    order, relations = (safe_xml(archive.read(part)) for part in parts)
    targets = {r.get('Id'): r.get('Target', '') for r in relations
               if r.get('TargetMode') != 'External' and r.get('Type', '').endswith('/slide')}
    indexed = {item.filename: item for item in members}
    slides = []
    for entry in order.findall('{*}sldIdLst/{*}sldId'):
        rel = next((v for k, v in entry.attrib.items() if k.endswith('}id')), '')
        target = targets.get(rel, '')
        path = target[1:] if target.startswith('/') else 'ppt/' + target
        if path not in indexed:
            raise ValueError('Слайд недоступен.')
        slides.append(indexed[path])
    if not slides or len(slides) > 40 or len({s.filename for s in slides}) != len(slides):
        raise ValueError('Некорректный список слайдов.')
    return slides


def office_sections(content, kind):
    with ZipFile(BytesIO(content)) as archive:
        items = archive.infolist()
        if len(items) > 500:
            raise ValueError('Слишком много частей документа.')
        if kind == 'docx':
            members = [item for item in items if item.filename == 'word/document.xml']
            namespace = WORD
        else:
            members = [item for item in items if SLIDE.fullmatch(item.filename)]
            namespace = DRAWING
        if (not members or len(members) > 40 or len({item.filename for item in members}) != len(members)
                or sum(item.file_size for item in members) > XML_LIMIT):
            raise ValueError('Структура документа превышает предел разбора.')
        if kind == 'pptx':
            members = ordered_slides(archive, members)
        sections = []
        remaining = XML_LIMIT
        for number, item in enumerate(members, 1):
            paragraphs = []
            with archive.open(item) as source:
                xml = source.read(remaining + 1)
            remaining -= len(xml)
            if remaining < 0:
                raise ValueError('Неподдерживаемая структура документа.')
            root = safe_xml(xml)
            for paragraph in root.iter(namespace + 'p'):
                line = ''.join(node.text or '' for node in paragraph.iter(namespace + 't')).strip()
                if line:
                    paragraphs.append(line)
            if kind == 'docx':
                sections.extend((f'Абзац {i}', line) for i, line in enumerate(paragraphs, 1))
            elif paragraphs:
                sections.append((f'Слайд {number}', '\n'.join(paragraphs)))
    return sections


def run_reader(kind, content, *args, timeout=32):
    worker = Path(__file__).with_name('rich_document_reader.py')
    reply = subprocess.run([sys.executable, str(worker), kind, *args], input=content, capture_output=True,
                           timeout=timeout, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), check=True)
    return json.loads(reply.stdout)


def rich_excerpt(kind, content):
    try:
        result = run_reader(kind, content)
        return result['text'], result['coverage']
    except subprocess.TimeoutExpired:
        return '', 'Превышено время извлечения текста'
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, TypeError):
        return '', 'Текст извлечь не удалось'


def extract_excerpt(filename, content):
    kind = extension(filename)
    if kind not in SUPPORTED_EXTENSIONS:
        return '', 'Формат доступен для скачивания'
    if kind in RICH:
        return rich_excerpt(kind, content)
    try:
        text = '\n'.join(value for _, value in office_sections(content, kind)) if kind in OFFICE else content.decode('utf-8-sig')
    except (BadZipFile, RuntimeError, EOFError, NotImplementedError, ValueError, ElementTree.ParseError,
            ZipDataError):
        return '', 'Текст извлечь не удалось'
    text = text.replace('\r\n', '\n').replace('\r', '\n').strip()
    if not text or '\0' in text:
        return '', 'Нет доступного текста'
    return text[:EXCERPT_SIZE], 'Прочитан фрагмент текста' if len(text) > EXCERPT_SIZE else FULL_TEXT


def passage_terms(text):
    return {word[:5] for word in re.findall(r'[^\W_]+', text.casefold())
            if len(word) >= 3 or word.isdecimal()}


def review_passages(name, content, criteria):
    """Keep the per-file prompt budget while searching beyond the opening excerpt."""
    kind = extension(name)
    if kind not in OFFICE | PLAIN | {'pdf', 'xlsx'}:
        text, coverage = extract_excerpt(name, content)
        return ([('', text)] if text else []), coverage
    coverage = FULL_TEXT
    try:
        if kind in ('pdf', 'xlsx'):
            result = run_reader(kind, content, 'sections')
            sections = [(label, text) for label, text in result['sections']]
            coverage = result['coverage']
        elif kind in OFFICE:
            sections = office_sections(content, kind)
        else:
            text = content.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n').strip()
            if '\0' in text:
                return [], 'Нет доступного текста'
            sections = [('', text)]
    except subprocess.TimeoutExpired:
        return [], 'Превышено время извлечения текста'
    except (OSError, subprocess.CalledProcessError):
        return [], 'Текст извлечь не удалось'
    except (BadZipFile, RuntimeError, EOFError, NotImplementedError, ValueError, ElementTree.ParseError,
            ZipDataError):
        return [], 'Текст извлечь не удалось'
    if not sections or not any(text.strip() for _, text in sections):
        return [], coverage if coverage != FULL_TEXT else 'Нет доступного текста'
    if sum(len(text) + 1 for _, text in sections) <= EXCERPT_SIZE + 1:
        if kind in ('pptx', 'pdf', 'xlsx'):
            return sections, coverage
        return [('', '\n'.join(text for _, text in sections))], FULL_TEXT
    width = EXCERPT_SIZE // 3
    requests = [words for query in criteria if (words := passage_terms(query))]
    candidates = []
    for label, text in sections:
        for start in range(0, len(text), width - 48):
            excerpt = text[start:start + width]
            terms = passage_terms(excerpt)
            scores = [len(terms & words) / len(words) for words in requests]
            location = label or f'Символы {start + 1}–{start + len(excerpt)}'
            candidates.append((location, excerpt, scores))
            if start + width >= len(text):
                break
    chosen = []
    covered = set()
    for _ in range(min(3, len(candidates))):
        def rank(i):
            scores = candidates[i][2]
            return (sum(s for j, s in enumerate(scores) if j not in covered), sum(scores),
                    i == 0, i == len(candidates) - 1, -i)
        best = max((i for i in range(len(candidates)) if i not in chosen), key=rank)
        chosen.append(best)
        covered.update(j for j, score in enumerate(candidates[best][2]) if score)
    selected = [candidates[i][:2] for i in sorted(chosen)]
    status = 'Отобраны фрагменты для проверки'
    return selected, status if coverage == FULL_TEXT else coverage + '. ' + status
