"""Read-only view of one immutable submission attachment."""
from html import escape
from subprocess import SubprocessError

from attachment_text import RICH, extension, extract_excerpt, run_reader


def preview_body(filename, content, download_url, page):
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
            body = navigation + (f'<img style="max-width:100%;height:auto" alt="Материал сдачи, страница {page}" '
                                 f'src="data:image/jpeg;base64,{view["image"]}">')
        except (SubprocessError, OSError, ValueError):
            body = '<p>Не удалось показать эту страницу. Можно скачать оригинал.</p>'
    else:
        text, coverage = extract_excerpt(filename, content)
        body = f'<p>{escape(coverage)}</p><pre style="white-space:pre-wrap;overflow-wrap:anywhere">{escape(text)}</pre>'
    return (f'<main class="team-page" style="min-width:0;overflow-wrap:anywhere"><h1>{escape(filename)}</h1>'
            f'<p><a class="action-link" href="{download_url}">Скачать оригинал</a></p>{body}</main>')
