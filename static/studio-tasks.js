/* One set of rows serves the list, the three lanes and the stage inspector.
   Dates and permissions arrive from the server. No local timezone arithmetic. */
const priorityNames = {urgent: 'Срочный', high: 'Высокий', normal: 'Обычный', low: 'Низкий'};
const ranks = Object.keys(priorityNames);
const baseSort = (a, b) => (a.days ?? Infinity) - (b.days ?? Infinity)
  || ranks.indexOf(a.priority) - ranks.indexOf(b.priority) || Number(a.id) - Number(b.id);
const normalize = text => text.trim().normalize('NFKC').toLowerCase().replaceAll('ё', 'е');
function matches(t, filters, stage, term) {
  return (!term || t.search.includes(term)) &&
    (!filters.assignee || t.assignee === filters.assignee) &&
    (!filters.priority || t.priority === filters.priority) &&
    (filters.scope === 'all' || t.stage === (filters.scope === 'free' ? 0 : stage)) &&
    (!filters.when || (filters.when === 'week' ? t.days !== null && t.days >= 0 && t.days < 7
      : filters.when === 'today' ? t.days === 0 : t.due === 'unset'));
}

function slice(t, key) {
  if (key === 'all') return true;
  if (key === 'mine') return t.mine;
  if (key === 'overdue') return t.due === 'overdue';
  return key === 'done' ? t.status === 'done' : t.status !== 'done';
}

function prepare(t) {
  return {...t, search: normalize(t.title + ' ' + t.name)};
}

function taskPath(pid, t, stage) {
  return '/project/' + pid + '?view_stage=' + (t.stage || stage) + '#task-' + t.id;
}

function updateInspector(tasks, pid) {
  const personal = tasks.filter(t => t.mine && t.status !== 'done').sort(baseSort);
  for (const section of document.querySelectorAll('[data-team-preview]')) {
    const number = Number(section.dataset.teamPreview);
    const mine = personal.filter(t => t.stage === number);
    section.querySelector('h2 small').textContent = mine.length;
    const block = document.createElement(mine.length ? 'ul' : 'p');
    if (!mine.length) block.textContent = 'Нет открытых задач на этом этапе.';
    for (const t of mine.slice(0, 4)) {
      const row = document.createElement('li');
      const link = document.createElement('a');
      link.href = taskPath(pid, t, number);
      const label = document.createElement('span');
      label.textContent = t.title;
      if (t.days !== null) {
        const due = document.createElement('small');
        due.className = 'studio-due' + (t.days < 0 ? ' deadline-overdue' : t.days <= 3 ? ' deadline-soon' : '');
        due.textContent = t.deadline;
        label.append(due);
      }
      link.append(label);
      row.append(link);
      block.append(row);
    }
    section.querySelector('h2').nextElementSibling.replaceWith(block);
  }
}

async function requestJSON(url, options = {}) {
  const controller = new AbortController();
  const clock = setTimeout(() => controller.abort(), 20000);
  try {
    const response = await fetch(url, {...options, credentials:'same-origin', cache:'no-store', signal:controller.signal});
    if (response.redirected || response.status === 401) throw new Error('Войдите в аккаунт заново.');
    if (!response.headers.get('content-type')?.includes('application/json')) throw new Error('Сервер не подтвердил действие.');
    const data = await response.json();
    if (!response.ok || data.success === false) throw new Error(data.error || 'Обновите задачи.');
    return data;
  } catch (error) {
    if (error instanceof TypeError || error.name === 'AbortError' || error instanceof SyntaxError) {
      throw new Error('Нет ответа сервера. Проверьте соединение и обновите задачи.');
    }
    throw error;
  } finally { clearTimeout(clock); }
}

export function setupTaskList(panel, currentStage, stages) {
  const root = panel.querySelector('[data-task-studio]');
  const find = s => root.querySelector(s);
  const all = s => [...root.querySelectorAll(s)];
  const pid = root.dataset.project;
  const list = find('[data-list]');
  const lanes = find('[data-lanes]');
  const search = find('input[type=search]');
  const settings = find('[data-settings]');
  const controls = find('#desk-controls');
  const filterButtons = all('[data-task-filter]');
  const selectors = {scope:find('[data-stage-scope]'), assignee:find('select[data-assignee]'),
    priority:find('select[data-priority]'), when:find('[data-when]'), sort:find('[data-sort]')};
  const empty = find('[data-scope-empty]');
  const banner = find('[data-task-message]');
  const retry = find('[data-task-refresh]');
  const saved = find('[data-saved-task]');
  const undo = find('[data-task-undo]');
  const source = find('[data-task-card]').content.firstElementChild;
  const limits = new Map();
  let activeLane = '';
  let active = 'all', view = 'list', busy = false, previous = null, dragged = null;
  let tasks = JSON.parse(find('[data-task-index]').textContent)?.map(prepare) ?? null;

  function notice(text, error = false) {
    banner.hidden = !text;
    banner.classList.toggle('has-error', error);
    banner.querySelector('span').textContent = text;
    saved.hidden = true;
    retry.hidden = !error;
    undo.hidden = !previous;
  }

  function showSettings(open) {
    controls.hidden = !open;
    settings.setAttribute('aria-expanded', String(open));
  }

  function card(t) {
    const row = source.cloneNode(true);
    Object.assign(row.dataset, {id:t.id, state:t.status, due:t.due, priority:t.priority, entryStage:t.stage});
    row.querySelector('a').href = taskPath(pid, t, currentStage());
    row.querySelector('strong').textContent = t.title;
    row.querySelector('small span').textContent = t.stage ? 'Этап ' + t.stage + ' · ' + stages[t.stage - 1].name : 'Без этапа';
    const priority = row.querySelector('em');
    priority.textContent = priorityNames[t.priority];
    priority.hidden = t.priority === 'normal';
    row.querySelector('.desk-assignee b').textContent = t.initials || '—';
    row.querySelector('.desk-assignee span').textContent = t.name;
    row.querySelector('.desk-date').title = t.deadline;
    row.querySelector('.desk-date span').textContent = t.when;
    const select = row.querySelector('select');
    select.value = t.status;
    row.querySelector('.desk-state span').textContent = select.selectedOptions[0].textContent;
    if (t.editable) {
      select.setAttribute('aria-label', 'Статус задачи «' + t.title + '»');
      select.disabled = busy;
      row.draggable = view === 'board' && !busy;
    } else {
      select.remove();
      row.querySelector('.desk-state svg').remove();
    }
    return row;
  }

  function fill(container, subset, key, amount) {
    const rows = container.querySelector('[data-rows]');
    const limit = limits.get(key) || amount;
    const content = document.createDocumentFragment();
    for (const t of subset.slice(0, limit)) content.append(card(t));
    if (limit < subset.length) {
      const more = document.createElement('button');
      more.className = 'desk-more';
      more.type = 'button';
      more.textContent = 'Показать ещё · ' + (subset.length - limit);
      more.addEventListener('click', () => {
        limits.set(key, limit + amount);
        fill(container, subset, key, amount);
        rows.children[limit]?.querySelector('a').focus();
      });
      content.append(more);
    }
    rows.replaceChildren(content);
  }

  function draw() {
    if (!tasks) return;
    const filters = Object.fromEntries(Object.entries(selectors).map(([k, el]) => [k, el.value]));
    const term = normalize(search.value);
    const group = tasks.filter(t => matches(t, filters, currentStage(), term));
    const visible = group.filter(t => slice(t, active));
    visible.sort((a,b) => Number(a.status === 'done') - Number(b.status === 'done') ||
      (filters.sort === 'new' ? Number(b.id) - Number(a.id) :
       filters.sort === 'priority' ? ranks.indexOf(a.priority) - ranks.indexOf(b.priority) : 0) || baseSort(a,b));
    for (const button of filterButtons) {
      const key = button.dataset.taskFilter;
      button.setAttribute('aria-pressed', String(active === key));
      button.querySelector('span').textContent = group.filter(t => slice(t, key)).length;
    }
    for (const button of all('[data-view]')) button.setAttribute('aria-pressed', String(button.dataset.view === view));
    let selected = 0;
    for (const chip of all('[data-clear]')) {
      const input = selectors[chip.dataset.clear];
      chip.hidden = input.selectedIndex <= 0;
      if (!chip.hidden) {
        selected++;
        const value = input.selectedOptions[0].textContent;
        chip.querySelector('span').textContent = value;
        chip.setAttribute('aria-label', 'Снять фильтр «' + value + '»');
      }
    }
    settings.querySelector('span').textContent = selected || '';
    list.hidden = view !== 'list' || !visible.length;
    lanes.hidden = view !== 'board' || !visible.length;
    empty.hidden = visible.length > 0;
    empty.querySelector('h3').textContent = tasks.length ? 'Подходящих задач нет' : 'Пока нет задач';
    empty.querySelector('button').hidden = !tasks.length;
    if (!list.hidden) fill(list, visible, 'list', 36);
    else list.querySelector('[data-rows]').replaceChildren();
    find('.desk-mobile-lanes').hidden = lanes.hidden;
    if (!lanes.hidden && !visible.some(t => t.status === activeLane)) {
      activeLane = ['todo','progress','done'].find(key => visible.some(t => t.status === key));
    }
    for (const lane of all('[data-lane]')) {
      if (lanes.hidden) { lane.querySelector('[data-rows]').replaceChildren(); continue; }
      const key = lane.dataset.lane;
      const subset = visible.filter(t => t.status === key);
      lane.querySelector('h3 span').textContent = subset.length;
      lane.toggleAttribute('data-current', key === activeLane);
      const toggle = find('[data-mobile-lane="' + key + '"]');
      toggle.querySelector('span').textContent = subset.length;
      toggle.setAttribute('aria-pressed', String(key === activeLane));
      toggle.disabled = !subset.length;
      lane.querySelector('p').hidden = subset.length > 0;
      fill(lane, subset, key, 12);
    }
    find('[data-task-count]').textContent = 'Найдено ' + visible.length + ' из ' + tasks.length;
    find('[data-task-controls]').hidden = !tasks.length;
    find('.desk-task-footer').hidden = false;
  }

  function apply() {
    const url = new URL(location.href);
    const set = (key, value) => value ? url.searchParams.set(key, value) : url.searchParams.delete(key);
    for (const [k, el] of Object.entries(selectors)) set(k, el.selectedIndex > 0 ? el.value : '');
    set('q', search.value.trim());
    set('filter', active === 'all' ? '' : active);
    set('view', view === 'list' ? '' : view);
    history.replaceState(null, '', url);
    limits.clear();
    draw();
  }

  function restore() {
    const params = new URL(location.href).searchParams;
    for (const [k, el] of Object.entries(selectors)) {
      el.value = params.get(k) || '';
      if (el.selectedIndex < 0) el.selectedIndex = 0;
    }
    search.value = (params.get('q') || '').slice(0,100);
    active = filterButtons.find(b => b.dataset.taskFilter === params.get('filter'))?.dataset.taskFilter || 'all';
    view = params.get('view') === 'board' ? 'board' : 'list';
    if (tasks) draw();
    else if (!busy) reload();
  }

  function revealNotice() {
    const box = banner.getBoundingClientRect();
    if (!panel.hidden && (box.top < 0 || box.bottom > innerHeight)) banner.scrollIntoView({block:'nearest'});
  }

  async function reload() {
    if (busy) return;
    busy = true;
    previous = null;
    notice('Обновляем задачи…');
    root.setAttribute('aria-busy','true');
    for (const select of all('.desk-task select')) select.disabled = true;
    try {
      const result = await requestJSON('/next/project/' + pid + '/task-index');
      tasks = result.tasks.map(prepare);
      updateInspector(tasks, pid);
      notice('');
    } catch (error) {
      notice(error.message, true);
      revealNotice();
    } finally {
      busy = false;
      root.removeAttribute('aria-busy');
      draw();
    }
  }

  async function move(id, target, reverting = false) {
    const index = tasks.findIndex(t => t.id === id);
    const t = tasks[index];
    if (busy || !t?.editable || t.status === target) return;
    const wasFocused = document.activeElement?.closest('.desk-task')?.dataset.id === id;
    busy = true;
    previous = null;
    notice('Сохраняем статус…');
    root.setAttribute('aria-busy','true');
    for (const select of all('.desk-task select')) {
      select.disabled = true;
      if (select.closest('.desk-task').dataset.id === id) select.value = t.status;
    }
    try {
      const result = await requestJSON('/project/' + pid + '/status', {
        method:'POST', headers:{'Content-Type':'application/json','X-CSRF-Token':root.dataset.token},
        body: JSON.stringify({task_id:Number(t.id), status:target, expected:t.status, response:'task'})
      });
      if (result.task?.id !== id || result.task.status !== target) throw new Error('Изменение не подтверждено.');
      tasks[index] = prepare(result.task);
      activeLane = target;
      if (!reverting) previous = {id, status:t.status};
      updateInspector(tasks, pid);
      const label = source.querySelector('option[value="' + target + '"]').textContent;
      notice(reverting ? 'Предыдущий статус восстановлен.' : t.title + ' · ' + label);
    } catch (error) {
      notice(error.message, true);
    } finally {
      busy = false;
      root.removeAttribute('aria-busy');
      draw();
      if (wasFocused || reverting) {
        const updated = find('.desk-task[data-id="' + id + '"] select');
        const control = retry.hidden ? updated || (!undo.hidden && undo) || search : retry;
        control.focus({preventScroll:true});
      }
      revealNotice();
    }
  }

  settings.addEventListener('click', () => showSettings(controls.hidden));
  for (const button of all('[data-view]')) {
    button.addEventListener('click', () => { view = button.dataset.view; apply(); });
  }
  for (const button of filterButtons) {
    button.addEventListener('click', () => { active = button.dataset.taskFilter; apply(); });
  }
  for (const select of Object.values(selectors)) select.addEventListener('change', apply);
  for (const chip of all('[data-clear]')) {
    chip.addEventListener('click', () => {
      selectors[chip.dataset.clear].selectedIndex = 0;
      apply();
      settings.focus();
    });
  }
  search.addEventListener('input', apply);
  find('[data-clear-tasks]').addEventListener('click', () => {
    search.value = '';
    active = 'all';
    for (const select of Object.values(selectors)) select.selectedIndex = 0;
    apply();
    search.focus();
  });
  retry.addEventListener('click', reload);
  undo.addEventListener('click', () => { if (previous) move(previous.id, previous.status, true); });
  root.addEventListener('change', e => {
    const row = e.target.closest('.desk-task');
    if (row && e.target.matches('select')) move(row.dataset.id, e.target.value);
  });
  lanes.addEventListener('dragstart', e => {
    const row = e.target.closest('.desk-task[draggable=true]');
    if (!row || busy || e.target.closest('select')) { e.preventDefault(); return; }
    dragged = row;
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', row.dataset.id);
    row.classList.add('is-moving');
  });
  function clearDrag() {
    dragged?.classList.remove('is-moving');
    dragged = null;
    for (const lane of all('.is-target')) lane.classList.remove('is-target');
  }
  lanes.addEventListener('dragend', clearDrag);
  for (const lane of all('[data-lane]')) {
    lane.addEventListener('dragover', e => {
      if (!dragged || dragged.dataset.state === lane.dataset.lane) return;
      e.preventDefault();
      lane.classList.add('is-target');
    });
    lane.addEventListener('dragleave', e => {
      if (!lane.contains(e.relatedTarget)) lane.classList.remove('is-target');
    });
    lane.addEventListener('drop', e => {
      if (!dragged) return;
      e.preventDefault();
      const id = dragged.dataset.id;
      clearDrag();
      move(id, lane.dataset.lane);
    });
  }
  for (const button of all('[data-mobile-lane]')) {
    button.addEventListener('click', () => { activeLane = button.dataset.mobileLane; draw(); });
  }
  taskDrawer(root, currentStage, (t, isNew) => {
    previous = null;
    if (!tasks) { reload(); return; }
    const index = tasks.findIndex(item => item.id === t.id);
    if (index >= 0) tasks[index] = prepare(t);
    else tasks.push(prepare(t));
    activeLane = t.status;
    updateInspector(tasks, pid);
    draw();
    notice(isNew ? 'Задача создана.' : 'Изменения сохранены.');
    saved.href = taskPath(pid, t, currentStage());
    saved.dataset.id = t.id;
    saved.hidden = false;
    revealNotice();
  }, requestJSON);
  panel.addEventListener('scope-change', () => { limits.clear(); draw(); });
  window.addEventListener('pageshow', event => { if (event.persisted && !panel.hidden) reload(); });
  find('.desk-fallback').hidden = true;
  return restore;
}

/* The form uses the ordinary task routes. Native links still work without
   dialog support, when opening in a new tab or before the module loads. */
function taskDrawer(root, currentStage, onSaved, requestTask) {
  const dialog = root.querySelector('.desk-drawer');
  if (!dialog?.showModal) return;
  const pid = root.dataset.project;
  const find = name => dialog.querySelector(name);
  const title = find('h2');
  const error = find('[role=alert]');
  const info = find('[data-task-info]');
  const form = find('form');
  let detail = null;
  let opening = 0;
  let dirty = false;
  let pending = false;
  const message = text => { error.hidden = !text; error.textContent = text; };

  function dismiss() {
    if (pending) return;
    if (dirty && !window.confirm('Закрыть задачу без сохранения изменений?')) return;
    dirty = false;
    opening++;
    dialog.close();
  }
  dialog.addEventListener('cancel', event => { event.preventDefault(); dismiss(); });
  find('[data-close-task]').addEventListener('click', dismiss);
  window.addEventListener('beforeunload', event => {
    if (pending || dirty) { event.preventDefault(); event.returnValue = ''; }
  });

  function showForm() {
    const t = detail?.task;
    message('');
    title.textContent = t ? 'Редактировать задачу' : 'Добавить задачу';
    info.hidden = true;
    form.hidden = false;
    form.action = '/project/' + pid + (t ? '/edit/' + t.id : '/add');
    form.reset();
    const fields = form.elements;
    fields.namedItem('task_version').value = detail?.version || '';
    fields.namedItem('title').value = t?.title || '';
    fields.namedItem('description').value = detail?.description || '';
    fields.namedItem('priority').value = t?.priority || 'normal';
    fields.namedItem('deadline').value = detail?.deadline || '';
    fields.namedItem('stage_number').value = t ? t.stage || '' : currentStage();
    const assignee = fields.namedItem('assignee_id');
    assignee.value = t && t.assignee !== '0' ? t.assignee : '';
    if (assignee.selectedIndex === -1) {
      message('Состав команды изменился. Обновите страницу перед редактированием.');
      form.hidden = true;
      return;
    }
    const save = find('[type=submit]');
    save.textContent = t ? 'Сохранить' : 'Добавить';
    save.disabled = false;
    if (!dialog.open) dialog.showModal();
    fields.namedItem('title').focus();
    fields.namedItem('title').setSelectionRange(0, 0);
  }

  async function showDetails(id, path) {
    const ticket = ++opening;
    detail = null;
    message('');
    if (form) form.hidden = true;
    info.hidden = true;
    title.textContent = 'Открываем задачу…';
    dialog.showModal();
    try {
      const result = await requestTask('/next/project/' + pid + '/task-index/' + id);
      if (!dialog.open || ticket !== opening) return;
      detail = result;
      const t = result.task;
      title.textContent = t.title;
      const status = root.querySelector('[data-task-card]').content.querySelector('option[value="' + t.status + '"]');
      find('[data-summary]').textContent = (t.stage ? 'Этап ' + t.stage : 'Без этапа') + ' · ' + status.textContent;
      find('[data-description]').textContent = result.description;
      find('[data-description]').hidden = !result.description;
      find('[data-task-person]').textContent = t.name;
      find('[data-task-due]').textContent = t.deadline;
      find('[data-task-priority]').textContent = priorityNames[t.priority];
      const reports = find('[data-reports]');
      reports.replaceChildren();
      if (result.updates.length) {
        const heading = document.createElement('h3');
        heading.textContent = result.more ? 'Последние три отчёта' : 'Отчёты';
        reports.append(heading);
        for (const update of result.updates) {
          const caption = document.createElement('small');
          const body = document.createElement('p');
          caption.textContent = update.author + ' · ' + update.when;
          body.textContent = update.body;
          reports.append(caption, body);
        }
      }
      find('[data-task-source]').href = path;
      if (form) find('[data-edit-task]').hidden = !result.version;
      info.hidden = false;
    } catch (e) {
      if (dialog.open && ticket === opening) { title.textContent = 'Не удалось открыть задачу'; message(e.message); }
    }
  }

  root.addEventListener('click', event => {
    const link = event.target.closest('a[data-detail],a[data-create-task]');
    if (!link || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey || event.defaultPrevented) return;
    event.preventDefault();
    dirty = false;
    if (link.hasAttribute('data-create-task')) {
      detail = null;
      showForm();
    } else {
      showDetails(link.dataset.id || link.closest('.desk-task').dataset.id, link.href);
    }
  });
  if (!form) return;
  find('[data-edit-task]').addEventListener('click', showForm);
  find('[data-cancel-task]').addEventListener('click', dismiss);
  form.addEventListener('input', () => { dirty = true; });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (pending) return;
    const body = new URLSearchParams(new FormData(form));
    const controls = [...form.elements].filter(element => !element.disabled);
    pending = true;
    message('');
    controls.forEach(element => { element.disabled = true; });
    find('[data-close-task]').disabled = true;
    form.setAttribute('aria-busy','true');
    try {
      const result = await requestTask(form.action, {method:'POST', body, redirect:'error', headers:{'X-M-Flow-Task':'1'}});
      if (!result.task?.id) throw new Error('Проверьте, сохранилась ли задача.');
      dirty = false;
      dialog.close();
      onSaved(result.task, !detail);
    } catch (e) {
      message(e.message);
      error.scrollIntoView({block:'nearest'});
    } finally {
      pending = false;
      controls.forEach(element => { element.disabled = false; });
      find('[data-close-task]').disabled = false;
      form.removeAttribute('aria-busy');
    }
  });
}
