const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../static/kanban.js'), 'utf8');
function setup(response) {
  const column = {dataset: {status: 'todo'}};
  const select = {value: 'done', disabled: false};
  const priority = {value: 'high', disabled: false, dataset: {savedValue: 'normal'}};
  const classes = new Set(), alerts = [], badge = {}, dueClasses = new Set(['deadline-overdue']);
  const deadline = {classList: {toggle: (name, on) => on ? dueClasses.add(name) : dueClasses.delete(name)}};
  const card = {dataset: {taskId: '1', deadline: ''}, closest: () => column,
    querySelectorAll: () => [select, priority],
    querySelector: selector => selector === '.task-status-select' ? select : selector === '.task-priority' ? badge : selector === '.task-deadline' ? deadline : null,
    classList: {toggle: (name, on) => on ? classes.add(name) : classes.delete(name)}};
  priority.closest = () => card;
  const elements = {
    '[data-project-progress]': {}, '[data-project-progress-fill]': {style: {}},
    '[data-project-progress-text]': {}, '#board-status': {hidden: true},
    '[data-workspace-task-summary]': {}, '[data-task-deadline]': {},
    '[data-board-refresh]': {dataset: {boardRefresh: '0'}},
    '[data-student-progress="3"]': {}, '[data-deadline-strip]': {hidden: false},
    '[data-deadline-list]': {children: [], replaceChildren() { this.children = []; }, appendChild(child) { this.children.push(child); }}
  };
  elements['meta[name="csrf-token"]'] = {content: 'test-csrf-token'};
  const requests = [];
  const context = {Date: class { constructor() { throw new Error('Device timezone must not calculate deadlines'); } }, URLSearchParams, alert: message => alerts.push(message),
    window: {location: {pathname: '/project/1'}}, location: {reload() {}},
    fetch: async (url, options) => { requests.push({url, options}); if (response instanceof Error) throw response; return response; },
    document: {addEventListener() {}, querySelectorAll: () => [],
      createElement: () => ({children: [], appendChild(child) { this.children.push(child); }}),
      querySelector: selector => selector.includes('.kanban-column[data-status=') ?
        {appendChild: () => column.dataset.status = 'done'} : elements[selector] || null}
  };
  vm.createContext(context); vm.runInContext(source, context);
  return {context, card, select, priority, column, classes, alerts, elements, requests, badge, deadline, dueClasses};
}
(async () => {
  const success = setup({ok: true, status: 200, json: async () => ({success: true,
    metrics: {percent: 50, done: 1, total: 2, overdue: 0}, deadline_text: 'Нет незавершённых задач со сроком',
    task_deadline: {text: 'Завершено · 11.10.2026', css: ''}, deadline_tasks: [], students: [{id: 3, done: 1, total: 1}]})});
  await success.context.moveTask(success.card, 'done');
  assert.equal(success.column.dataset.status, 'done');
  assert.equal(JSON.parse(success.requests[0].options.body).expected, 'todo');
  assert.equal(success.elements['[data-project-progress]'].textContent, '50%');
  assert.equal(success.elements['[data-workspace-task-summary]'].textContent, '1 из 2 · просрочено 0');
  assert.equal(success.elements['[data-task-deadline]'].textContent, 'Нет незавершённых задач со сроком');
  assert.equal(success.elements['[data-student-progress="3"]'].textContent, '1 из 1 задач · 100%');
  assert.equal(success.select.disabled, false);
  assert.equal(success.deadline.textContent, 'Завершено · 11.10.2026');
  assert.equal(success.dueClasses.has('deadline-overdue'), false);
  assert.equal(success.elements['[data-deadline-strip]'].hidden, true);
  success.context.updateDeadlineStrip([{id: 1, title: '<script>Task</script>', text: 'Сегодня · 13.10.2026'}]);
  assert.equal(success.elements['[data-deadline-strip]'].hidden, false);
  const link = success.elements['[data-deadline-list]'].children[0].children[0];
  assert.equal(link.href, '/project/1#task-1');
  assert.equal(link.textContent, '<script>Task</script> — Сегодня · 13.10.2026');
  const reopened = setup({ok: true, status: 200, json: async () => ({success: true,
    task_deadline: {text: 'Просрочено на 2 дня · 11.10.2026', css: 'deadline-overdue'}})});
  reopened.column.dataset.status = 'done';
  await reopened.context.moveTask(reopened.card, 'progress');
  assert.equal(reopened.dueClasses.has('deadline-overdue'), true);
  assert.equal(reopened.deadline.textContent, 'Просрочено на 2 дня · 11.10.2026');
  assert.equal(success.requests[0].options.headers['X-CSRF-Token'], 'test-csrf-token');
  for (const response of [new Error('offline'), {ok: false, status: 403, json: async () => ({success: false, error: 'Нет доступа'})},
                          {ok: false, status: 400, json: async () => ({success: false, error: 'Форма устарела'})},
                          {ok: false, status: 401}, {ok: true, redirected: true}]) {
    const failure = setup(response);
    await failure.context.moveTask(failure.card, 'done');
    assert.equal(failure.column.dataset.status, 'todo', 'Failed save must not move the card');
    assert.equal(failure.select.value, 'todo');
    assert.equal(failure.select.disabled, false);
    assert.equal(failure.card.dataset.saving, undefined);
    assert.equal(failure.alerts.length, 1);
  }
  const priorityFailure = setup(new Error('offline'));
  priorityFailure.elements['#board-status'].hidden = false;
  priorityFailure.elements['#board-status'].textContent = 'Приоритет задачи сохранён.';
  await priorityFailure.context.changePriority(priorityFailure.priority);
  assert.equal(priorityFailure.elements['#board-status'].hidden, true);
  assert.equal(priorityFailure.elements['#board-status'].textContent, '');
  assert.equal(priorityFailure.priority.value, 'normal');
  assert.equal(priorityFailure.priority.disabled, false);
  assert.equal(priorityFailure.requests[0].options.headers['X-CSRF-Token'], 'test-csrf-token');
  for (const payload of [null, [], 'not-an-object', 42]) {
    const malformed = setup({ok: true, status: 200, json: async () => payload});
    await malformed.context.moveTask(malformed.card, 'done');
    assert.match(malformed.alerts[0], /неожиданный ответ/);
    assert.equal(malformed.column.dataset.status, 'todo');
    assert.equal(malformed.select.value, 'todo');
    assert.equal(malformed.select.disabled, false);
  }
  const invalidSuccess = setup({ok: true, status: 200, json: async () => ({success: 'false'})});
  await invalidSuccess.context.moveTask(invalidSuccess.card, 'done');
  assert.equal(invalidSuccess.column.dataset.status, 'todo');
  assert.equal(invalidSuccess.alerts.length, 1);
  const prioritySuccess = setup({ok: true, status: 200, json: async () => ({success: true})});
  let reloads = 0;
  prioritySuccess.context.location.reload = () => reloads++;
  await prioritySuccess.context.changePriority(prioritySuccess.priority);
  assert.equal(reloads, 0, 'Unfiltered board must not reload after changing priority');
  assert.equal(prioritySuccess.priority.dataset.savedValue, 'high');
  assert.equal(prioritySuccess.card.dataset.priority, 'high');
  assert.equal(prioritySuccess.badge.textContent, 'Высокий');
  prioritySuccess.elements['[data-board-refresh]'].dataset.boardRefresh = '1';
  prioritySuccess.priority.value = 'low';
  await prioritySuccess.context.changePriority(prioritySuccess.priority);
  assert.equal(reloads, 1, 'Active priority filter must be refreshed');
  const filteredStatus = setup({ok: true, status: 200, json: async () => ({success: true})});
  filteredStatus.elements['[data-board-refresh]'].dataset.boardRefresh = '1';
  let statusReloads = 0;
  filteredStatus.context.location.reload = () => statusReloads++;
  await filteredStatus.context.moveTask(filteredStatus.card, 'done');
  assert.equal(statusReloads, 1, 'Filtered or deadline-sorted board reloads after confirmed status save');
  assert.equal(filteredStatus.column.dataset.status, 'todo', 'No premature local relocation before refreshed server view');
  assert.equal(filteredStatus.elements['#board-status'].hidden, true);
  const filteredFailure = setup({ok: false, status: 400, json: async () => ({success: false, error: 'Форма устарела'})});
  filteredFailure.elements['[data-board-refresh]'].dataset.boardRefresh = '1';
  let failedReloads = 0;
  filteredFailure.context.location.reload = () => failedReloads++;
  await filteredFailure.context.moveTask(filteredFailure.card, 'done');
  await filteredFailure.context.changePriority(filteredFailure.priority);
  assert.equal(failedReloads, 0, 'Denied save never reloads or presents success');
  assert.equal(filteredFailure.select.value, 'todo');
  assert.equal(filteredFailure.priority.value, 'normal');
  const workspaceFailure = setup({ok: false, status: 403, json: async () => ({success: false, error: 'Нет доступа'})});
  workspaceFailure.elements['#task-board'] = {dataset: {workspace: '1'}};
  workspaceFailure.elements['#board-status'].scrollIntoView = () => {};
  workspaceFailure.card.dataset.taskState = 'todo';
  const detailStatus = {value: 'done', disabled: false};
  workspaceFailure.card.querySelectorAll = selector => selector === '.task-status-select' ?
    [workspaceFailure.select, detailStatus] : [workspaceFailure.select, detailStatus, workspaceFailure.priority];
  await workspaceFailure.context.moveTask(workspaceFailure.card, 'done');
  assert.equal(workspaceFailure.select.value, 'todo', 'Denied save restores the list status');
  assert.equal(detailStatus.value, 'todo', 'Denied save also restores the status inside the drawer');
  assert.equal(workspaceFailure.priority.value, 'high', 'Restoring statuses never changes priority');
  assert.equal(workspaceFailure.elements['#board-status'].textContent, 'Нет доступа');
  // An in-flight save may not mutate the visible board or signal success.
  const pending = setup({});
  let finishSave;
  pending.context.fetch = () => new Promise(resolve => { finishSave = resolve; });
  const moving = pending.context.moveTask(pending.card, 'done');
  assert.equal(pending.column.dataset.status, 'todo');
  assert.equal(pending.select.disabled, true);
  assert.equal(pending.elements['#board-status'].hidden, true);
  finishSave({ok: true, status: 200, json: async () => ({success: true})});
  await moving;
  assert.equal(pending.column.dataset.status, 'done');
  const cards = [{dataset: {priority: 'low', taskId: '1'}}, {dataset: {priority: 'urgent', taskId: '3'}},
                 {dataset: {priority: 'urgent', taskId: '2'}}];
  const ordered = [];
  prioritySuccess.context.sortTaskCards({querySelectorAll: () => cards, appendChild: card => ordered.push(card.dataset.taskId)});
  assert.deepEqual(ordered, ['2', '3', '1']);
  const drag = setup({});
  const cardEvents = {}, columnEvents = {};
  drag.card.draggable = true;
  drag.card.addEventListener = (key, fn) => cardEvents[key] = fn;
  drag.card.classList.add = value => drag.classes.add(value);
  drag.card.classList.remove = value => drag.classes.delete(value);
  const targetColumn = {dataset:{status:'done'},addEventListener:(key,fn)=>columnEvents[key]=fn,
    classList:{add(){},remove(){}},contains:()=>false};
  drag.context.document.querySelectorAll = selector => selector === '.task-card' ? [drag.card] : selector === '.kanban-column' ? [targetColumn] : [];
  drag.context.document.querySelector = selector => selector === '.dragging' ? drag.card : null;
  drag.context.updateKanbanCounts = () => {};
  let dropped;
  drag.context.moveTask = (card,status) => dropped = {card,status};
  drag.context.setupKanban();
  let prevented = false;
  cardEvents.dragstart({target:{closest:()=>({tagName:'DIALOG'})},preventDefault(){prevented=true;}});
  assert.equal(prevented,true,'Dragging inside the detail dialog must not drag its task');
  cardEvents.dragstart({target:{closest:()=>null},preventDefault(){throw Error('Unexpected denial');}});
  assert.ok(drag.classes.has('dragging'));
  columnEvents.drop({preventDefault(){}});
  assert.equal(dropped.card,drag.card);
  assert.equal(dropped.status,'done','Dropping uses the same permission-checked save path');
  console.log('Kanban checks passed: save, live metrics, student progress, network errors, denied access, expired session.');
})().catch(error => { console.error(error); process.exitCode = 1; });
