"""Shared presentation components. No database access or permission decisions."""
from html import escape
from html.parser import HTMLParser


def document_title(html):
    class Heading(HTMLParser):
        def __init__(self):
            super().__init__()
            self.capture = False
            self.complete = False
            self.text = []

        def handle_starttag(self, tag, attrs):
            if tag == 'h1' and not self.complete:
                self.capture = True

        def handle_data(self, data):
            if self.capture:
                self.text.append(data)

        def handle_endtag(self, tag):
            if tag == 'h1' and self.capture:
                self.capture, self.complete = False, True

    heading = Heading()
    heading.feed(html)
    text = ' '.join(' '.join(heading.text).split())[:180]
    return escape(f'{text} — M-Flow' if text else 'M-Flow — проекты и задачи')


# One source for server SVGs and the generated decorative CSS masks.
_ICONS = {
    'mail': '<rect x="2.5" y="4.5" width="19" height="15" rx="3"/><path d="m3.5 6 7 6a2.4 2.4 0 0 0 3 0l7-6"/>',
    'key': '<path d="M10 10a6 6 0 1 1 4 4l-2 2H9v3H6v2H3v-4Z"/><circle cx="16.5" cy="7.5" r="1"/>',
    'help': '<circle cx="12" cy="12" r="9.5"/><path d="M9 9a3 3 0 1 1 4.5 2.6C12.5 12.2 12 13 12 14m0 3v.2"/>',
    'lock': '<rect x="4.5" y="10" width="15" height="11" rx="3"/><path d="M8 10V7a4 4 0 1 1 8 0v3m-4 4.5v2"/>',
    'clock': '<circle cx="12" cy="12" r="9.5"/><path d="M12 6.5V12l3.5 2.5"/>',
    'download': '<path d="M12 3v12m-5-5 5 5 5-5M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>',
    'document': '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9l-6-6Zm0 0v6h6M8 13h8m-8 4h5"/>',
    'home': '<path d="M3 10.5q0-1 .9-1.7L10.7 3a2 2 0 0 1 2.6 0l6.8 5.8q.9.7.9 1.7V19a2 2 0 0 1-2 2h-4v-6a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v6H5a2 2 0 0 1-2-2Z"/>',
    'folder': '<path d="M2.5 7A2.5 2.5 0 0 1 5 4.5h4l2.5 2.7H19a2.5 2.5 0 0 1 2.5 2.5V17a2.5 2.5 0 0 1-2.5 2.5H5A2.5 2.5 0 0 1 2.5 17ZM3 10.5h18"/>',
    'groups': '<path d="m2 9 10-5 10 5-10 5zM6 11v5.5q6 5 12 0V11m3-1v6"/>',
    'teacher': '<path d="M4 6V4a1 1 0 0 1 1-1h15a1 1 0 0 1 1 1v11H11m5-3h3M2 21v-2a4 4 0 0 1 4-4h3l5-5"/><circle cx="6" cy="10" r="2.6"/>',
    'team': '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 5 0 0 1 13 0M16 5a3.3 3.3 0 0 1 0 6.4m1 3.7q4.5.8 4.5 4.9"/>',
    'results': '<path d="M4 20V10m5 10V4m5 16v-7m5 7V7" stroke-width="2.6"/>',
    'review': '<rect x="8" y="2.5" width="8" height="5" rx="2"/><path d="M8 5H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2M8 14l2.6 2.5L16 11"/>',
    'settings': '<path d="M4 5h16M4 12h16M4 19h16"/><circle cx="9" cy="5" r="2.5" fill="currentColor"/><circle cx="15" cy="12" r="2.5" fill="currentColor"/><circle cx="8" cy="19" r="2.5" fill="currentColor"/>',
    'profile': '<circle cx="12" cy="12" r="9.5"/><circle cx="12" cy="9.5" r="3"/><path d="M5.5 19a7 6 0 0 1 13 0"/>',
    'assessment': '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 16v-3M12 16V8M16 16v-5"/>',
    'arrow': '<path d="M4 12h16m-6-6 6 6-6 6"/>',
    'arrow-left': '<path d="M20 12H4m6-6-6 6 6 6"/>',
    'external': '<path d="M14 4h6v6m0-6-9 9M10 5H6a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-4"/>',
    'menu': '<path d="M4 6h16M4 12h16M4 18h16"/>',
    'close': '<path d="m6 6 12 12M18 6 6 18"/>',
    'bell': '<path d="M5.5 10a6.5 6.5 0 0 1 13 0c0 3 1.1 4.3 2 5.5.6.9.1 2-1 2h-15c-1.1 0-1.6-1.1-1-2 .9-1.2 2-2.5 2-5.5ZM10 20.5q2 2 4 0M12 2v1.5"/>',
    'search': '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4.5 4.5"/>',
    'filter': '<path d="M4 7h1.5M10.5 7H20M4 17h9.5M18.5 17H20"/><circle cx="8" cy="7" r="2.5"/><circle cx="16" cy="17" r="2.5"/>',
    'plus': '<path d="M12 5v14M5 12h14"/>',
    'edit': '<path d="m14 5 5 5M4 20l5-1 11-11a2.1 2.1 0 0 0-5-5L4 14v6Z"/>',
    'save': '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h12l4 4v12a2 2 0 0 1-2 2ZM7 3v6h9V3M7 21v-7h10v7"/>',
    'send': '<path d="m3 10 18-7-7 18-3-8-8-3Zm8 3L21 3"/>',
    'check': '<path d="m5 12 4.5 4.5L19 7"/>',
    'return': '<path d="M9 5 4 10l5 5M4 10h9a6 6 0 0 1 0 12"/>',
    'trash': '<path d="M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7"/>',
    'logout': '<path d="M9 4H5a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h4M14 7l5 5-5 5M9 12h10"/>',
    'history': '<path d="M3 10a9 9 0 1 1 2 8M3 4v6h6M12 7v5l3 2"/>',
    'tasks': '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m6 9 1.5 1.5L10 8M13 9h5m-12 6 1.5 1.5L10 14m3 1h5"/>',
    'stages': '<path d="M3 17h4v-5h5V7h5V3m-3 0h3m-1 14 2 2 4-5"/>',
    'list': '<path d="M9 6h12M9 12h12M9 18h12M3 6h1M3 12h1M3 18h1"/>',
    'board': '<rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M9 4v16m6-16v16M5.5 8h1m5 0h1m5 0h1"/>',
    'overview': '<rect x="3" y="3" width="7" height="7" rx="1.8"/><rect x="14" y="3" width="7" height="7" rx="1.8"/><rect x="3" y="14" width="7" height="7" rx="1.8"/><rect x="14" y="14" width="7" height="7" rx="1.8"/>',
    'video': '<rect x="3" y="5" width="13" height="14" rx="2"/><path d="m16 10 5-3v10l-5-3"/>',
    'link': '<path d="m10 13 4-4M8.5 15l-1 1a3.5 3.5 0 0 1-5-5l4-4a3.5 3.5 0 0 1 5 0m1 2 1-1a3.5 3.5 0 0 1 5 5l-4 4a3.5 3.5 0 0 1-5 0"/>',
    'calendar': '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M8 3v4m8-4v4M3 10h18M8 14h1m4 0h1m-6 3h1"/>',
    'archive': '<rect x="3" y="3" width="18" height="5" rx="1"/><path d="M5 8v12h14V8M9 12h6"/>',
    'chevron': '<path d="m6 9 6 6 6-6"/>',
    'sun': '<circle cx="12" cy="12" r="4.5"/><path d="M12 1.8V4m0 16v2.2M1.8 12H4m16 0h2.2M4.8 4.8l1.6 1.6m11.2 11.2 1.6 1.6M4.8 19.2l1.6-1.6M17.6 6.4l1.6-1.6"/>',
    'moon': '<path d="M20.8 14.2A9.1 9.1 0 0 1 9.8 3.1a9.3 9.3 0 1 0 11 11.1Z"/><path d="M17 3v6m-3-3h6"/>',
}


def icon(name, navigation=False):
    classes = 'ui-icon ui-nav-icon' if navigation else 'ui-icon'
    return (f'<svg class="{classes}" viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" '
            'stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
            + _ICONS[name] + '</svg>')


APPEARANCE_VERSION = '20261118-home-settings'


def appearance_assets():
    return (f'<link rel="stylesheet" href="/static/appearance.css?v={APPEARANCE_VERSION}">'
            f'<link rel="stylesheet" href="/static/preferences.css?v={APPEARANCE_VERSION}">'
            f'<script src="/static/preferences.js?v={APPEARANCE_VERSION}"></script>')


def theme_button():
    return ('<button type="button" class="theme-toggle" data-theme-toggle hidden aria-label="Включить светлую тему">'
            f'<span data-theme-icon="light">{icon("sun")}</span>'
            f'<span data-theme-icon="dark">{icon("moon")}</span></button>')


def access_header(href='/login', *, show_theme=True):
    theme = theme_button() if show_theme else ''
    return (f'<header class="access-topbar"><a class="brand" href="{escape(href, quote=True)}">'
            f'M-Flow<span class="ui-brand-dot">.</span></a>{theme}</header>')


def access_footer(*, orbit=False, show_theme=True):
    motion = ('''<button type="button" class="auth-orbit-toggle" data-orbit-pause aria-label="Пауза анимации"
                        aria-pressed="false" hidden><span aria-hidden="true"></span></button>''' if orbit else '')
    controls = motion + (theme_button() if show_theme else '')
    options = f'<div class="auth-page-options">{controls}</div>' if controls else ''
    return f'<footer class="auth-page-footer"><a href="/data">Данные и помощь</a>{options}</footer>'


def project_art():
    """Decorative diagram, independent of a project's data or subject."""
    return '''<div class="ui-project-art" aria-hidden="true"><svg viewBox="0 0 320 230" fill="none">
        <circle cx="210" cy="128" r="100" stroke="currentColor" opacity=".15"/>
        <circle cx="210" cy="128" r="75" stroke="currentColor" opacity=".12"/>
        <path d="m71 114 91-52 103 58-91 53Z" fill="currentColor" fill-opacity=".08" stroke="currentColor" stroke-opacity=".6"/>
        <path d="m71 114 103 59v40L71 154Zm103 59 91-53v40l-91 53Z" stroke="currentColor" stroke-opacity=".6"/>
        <path d="m108 92 102 59m-65-80 103 59M108 135v40m36-20v40m62-40v40m30-58v40" stroke="currentColor" opacity=".45"/>
        <path d="m133 112 27-16 30 17-27 16Z" fill="currentColor" fill-opacity=".8"/>
        <path d="m133 112 30 17v23l-30-17Zm30 17 27-16v23l-27 16Z" fill="currentColor" fill-opacity=".35" stroke="currentColor"/>
        <circle cx="74" cy="74" r="5" fill="currentColor"/><path d="M74 74h40m-40 0V52" stroke="currentColor" opacity=".5"/>
        <path d="m257 69 8-8m-5-7 8 8M51 183h35m-18-18v35" stroke="currentColor" opacity=".5"/>
        </svg></div>'''


def shell_header(user, path, bell, query=None):
    teacher = user['role'] == 'teacher'
    home = '/teacher' if teacher else '/'
    current = ('review' if path == '/teacher/review' else 'groups' if path.startswith('/groups') else 'team' if path.startswith('/teams') else 'profile' if path == '/skills' else 'supervision' if path == '/supervision'
               else 'next' if path == '/next' or path.startswith('/next/') else 'settings' if path == '/settings' else 'profile' if path.startswith('/profile')
               else 'plan' if path == '/plan' else 'projects' if path.startswith('/project/') else 'home' if path in ('/', '/teacher') else '')
    query = query or {}
    selected = (query.get('project') or query.get('result_project', '')) if path == '/' else ''
    if not teacher and path.startswith('/project/'):
        selected = path.split('/')[2]
    project_home = (f'/?project={selected}' if isinstance(selected, str) and selected.isascii()
                    and selected.isdigit() and len(selected) <= 18 and int(selected) > 0 else '/')
    items = ([('home', 'home', 'Кабинет', home), ('review', 'review', 'Проверка работ', '/teacher/review'), ('projects', 'folder', 'Проекты учеников', '/teacher#teacher-projects'),
              ('groups', 'groups', 'Учебные группы', '/groups'), ('supervision', 'team', 'Руководство', '/supervision')]
             if teacher else [('home', 'home', 'Главная', '/'), ('plan', 'calendar', 'Мой план', '/plan'),
                            ('projects', 'folder', 'Мои проекты', project_home + '#my-projects'),
                              ('groups', 'groups', 'Учебные группы', '/groups'),
                              ('results', 'results', 'Мои результаты', project_home + '#student-results'), ('team', 'team', 'Участники и приглашения', '/teams')])
    def links():
        return ''.join(f'<a href="{url}" class="ui-nav-link" data-nav-key="{key}"'
                       + (' aria-current="page"' if current == key else '')
                       + f'>{icon(symbol, navigation=True)}<span>{label}</span></a>' for key, symbol, label, url in items)
    role = 'Учитель' if teacher else 'Ученик'
    logo = f'<a href="{home}" class="brand" aria-label="M-Flow — на главную">M-Flow<span class="ui-brand-dot">.</span></a>'
    secondary = ''.join(f'<a class="ui-nav-link" href="/{key}"'
                        + (' aria-current="page"' if current == key else '')
                        + f'>{icon("overview" if key == "next" else key, navigation=True)}<span>{label}</span></a>' for key, label in [('next', 'Редактор проектов'), ('profile', 'Мой профиль'), ('settings', 'Настройки')])
    new_project = (f'<a class="ui-nav-link ui-nav-action" href="{project_home}#project-create">'
                   f'{icon("plus", navigation=True)}<span>Новый проект</span></a>' if not teacher else '')
    name = escape(user['username'])
    avatar = f'<span class="ui-account-avatar" aria-hidden="true">{escape(user["username"][:1].upper())}</span>'
    profile_current = ' aria-current="page"' if current == 'profile' else ''
    return f'''<header class="main-header simple-header ui-sidebar" data-interface-shell="{user['role']}">
        <div class="ui-header-start"><details class="ui-mobile-menu">
            <summary aria-controls="ui-mobile-panel">{icon('menu')}<span>Меню</span></summary>
            <div class="ui-mobile-panel" id="ui-mobile-panel" aria-label="Навигация"><div class="ui-mobile-panel-top"><span class="ui-mobile-wordmark">M-Flow<span>.</span></span><button type="button" class="ui-icon-button" data-close-navigation aria-label="Закрыть меню">{icon('close')}</button></div>
            <div class="ui-drawer-identity">{avatar}<span><strong>{name}</strong><small>{role}</small></span></div>
            <nav aria-label="Мобильные разделы">{links()}</nav><nav class="ui-drawer-tools" aria-label="Действия и аккаунт">{new_project}{secondary}</nav></div>
            <button class="ui-mobile-backdrop" type="button" data-close-navigation aria-label="Закрыть навигацию"></button>
        </details>{logo}</div>
        <div class="header-actions"><div class="ui-sidebar-brand">{logo}</div>{bell}{theme_button()}
            <a class="ui-profile-link" href="/profile" aria-label="Мой профиль"{profile_current}>{avatar}
            <span class="ui-account-name"><strong>{name}</strong><small>{role}</small></span>{icon('chevron')}</a></div>
        <nav class="ui-primary-nav" aria-label="Основные разделы">{links()}</nav>
        <nav class="ui-sidebar-bottom" aria-label="Аккаунт">{new_project}{secondary}</nav>
    </header>'''
