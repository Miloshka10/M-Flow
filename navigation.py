"""Shared project links; callers must check project access before rendering."""
from interface import icon
import re
from html import escape
from urllib.parse import urlencode


def bounded_page(value):
    return int(value) if value.isascii() and value.isdigit() and 0 < len(value) <= 6 and int(value) > 0 else 1


def page_links(base, page, more, params=None, fragment='', *, page_key='page', page_total=None):
    def link(number, label):
        values = dict(params or {})
        values[page_key] = number
        query = escape(urlencode(values), quote=True)
        return f'<a href="{base}?{query}{fragment}">{label}</a>'
    links = []
    if page > 1:
        links.append(link(page - 1, 'Предыдущая страница'))
    if page_total is not None and page_total > 1:
        links.append(f'<span>Страница {page} из {page_total}</span>')
    if more:
        links.append(link(page + 1, 'Следующая страница'))
    return f'<nav class="page-links" aria-label="Страницы">{"".join(links)}</nav>' if links else ''


def paginate_projects(projects, raw_page):
    size = 12
    total = len(projects)
    pages = max(1, (total + size - 1) // size)
    page = min(bounded_page(raw_page), pages)
    start = (page - 1) * size
    return projects[start:start + size], page, pages


def task_url(task):
    stage = f"?view_stage={task['stage_number']}" if task.get('stage_number') else ''
    return f"/project/{task['project_id']}{stage}#task-{task['id']}"


def project_list_url(role, project_id=None):
    if role == 'teacher':
        return '/teacher#teacher-projects'
    return (f'/?project={int(project_id)}' if project_id else '/') + '#my-projects'


def stage_result_target(target):
    """Normalize a result action; ordinary stage selection keeps its own URL."""
    return target + '-result' if target and re.fullmatch(r'(?:/project/[0-9]+/)?stages#stage-[1-5]', target) else target


def center_url(params=None, work=None, page=None, detail=False):
    values = {k: v for k, v in (params or {}).items() if v not in ('', None)}
    if page is not None:
        values['page'] = page
    if work:
        values['work'] = work
    return '/teacher/review' + ('?' + urlencode(values) if values else '') + ('#review-detail' if detail else '')


def stage_editor_url(project_id, number):
    return f'/next/project/{project_id}?stage={number}'


def project_step_url(project_id, step):
    """Resolve the same primary action in the cabinet, classroom and project."""
    target = stage_result_target(step['target'])
    if not target:
        return None
    if target == '/supervision':
        return f'/supervision?project={project_id}'
    stage = re.fullmatch(r'stages#stage-([1-5])-result', target)
    if stage and step['key'] == 'review':
        return center_url(work=f'stage-{project_id}-{stage[1]}', detail=True)
    if step['key'] == 'defense-review':
        return center_url(work=f'defense-{project_id}', detail=True)
    if stage and step['key'] in ('revise', 'ready', 'work', 'start', 'teacher-missing'):
        return stage_editor_url(project_id, stage[1])
    if target.startswith('/'):
        return target
    return f'/project/{project_id}' + (target if target.startswith('#') else '/' + target)


def stage_feedback_url(project_id, number, decision_id):
    return f'/project/{project_id}/history?work=stage-{number}&entry={decision_id}#history-event-{decision_id}'


def project_navigation(project_id, active='overview'):
    base = f'/project/{project_id}'
    links = [('overview', base, 'Обзор'), ('tasks', base + '/stages', 'Работа над проектом'), ('team', base + '/team', 'Команда'),
             ('materials', base + '/materials', 'Материалы'), ('history', base + '/history', 'История'),
             ('finish', base + '/finish', 'Защита и результат')]
    section = 'finish' if active in ('preparation', 'defense', 'assessment', 'passport') else 'tasks' if active == 'stages' else 'overview' if active == 'criteria' else active
    nav = '<nav class="project-navigation" aria-label="Разделы проекта">' + ''.join(
        f'<a href="{href}" data-project-tab="{key}"' + (' aria-current="page"' if key == section else '')
        + f'>{icon("video" if key == "finish" else "folder" if key == "materials" else key)}<span>{label}</span></a>' for key, href, label in links)
    nav += '</nav>'
    if section == 'finish' and active != 'finish':
        finish_icons = {'finish': 'overview', 'passport': 'document', 'preparation': 'tasks', 'defense': 'video', 'assessment': 'assessment'}
        nav += '<nav class="ui-finish-navigation" aria-label="Завершение проекта">' + ''.join(
            f'<a href="{base}/{key}"' + (' aria-current="page"' if active == key else '') + f'>{icon(finish_icons[key])}{label}</a>'
            for key,label in [('finish','Сводка'),('passport','Паспорт проекта'),('preparation','Подготовка'),('defense','Видеозащита'),('assessment','Оценивание')]) + '</nav>'
    return nav
