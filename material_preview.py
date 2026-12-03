"""Read-only view of one immutable submission attachment."""
from html import escape
from subprocess import SubprocessError

from attachment_text import RICH, extension, extract_excerpt, run_reader


def preview_content(filename, content, page):
    kind = extension(filename)
    if kind in RICH - {'xlsx'}:
        try:
            view = run_reader(kind, content, 'preview', str(page), timeout=8)
            pages = view['pages']
            links = []
            if page > 1:
                links.append(f'<a href="?page={page - 1}">Предыдущая</a>')
            links.append(f'Страница {page} из {pages}')
            if page < pages:
                links.append(f'<a href="?page={page + 1}">Следующая</a>')
            navigation = '<nav aria-label="Страницы PDF">' + ' · '.join(links) + '</nav>' if kind == 'pdf' else ''
            return navigation, view['image'], True
        except (SubprocessError, OSError, ValueError):
            return '<p>Не удалось показать эту страницу. Можно скачать оригинал.</p>', None, False
    text, coverage = extract_excerpt(filename, content)
    body = f'<p>{escape(coverage)}</p><pre style="white-space:pre-wrap;overflow-wrap:anywhere">{escape(text)}</pre>'
    return body, None, bool(text) and page == 1
