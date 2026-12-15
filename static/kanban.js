/* One save path for mouse, touch and keyboard. Move cards only after server success. */
function updateKanbanCounts() {
  document.querySelectorAll('.kanban-column').forEach(column => {
    const cards = column.querySelector('.kanban-cards');
    const count = cards.querySelectorAll('.task-card').length;
    column.querySelector('.kanban-count').textContent = count;
    const empty = cards.querySelector('.kanban-empty');
    if (count && empty) empty.remove();
    if (!count && !empty) {
      const message = document.createElement('div');
      message.className = 'kanban-empty'; message.textContent = {todo:'Новые задачи появятся здесь.',progress:'Перенесите сюда задачу, которую начали.',done:'Здесь будут выполненные задачи.'}[column.dataset.status]; cards.appendChild(message);
    }
  });
}
async function saveTask(card, endpoint, value, expected) {
  if (card.dataset.saving === '1') throw new Error('Дождитесь сохранения задачи.');
  card.dataset.saving = '1';
  const message = document.querySelector('#board-status');
  if (message) { message.hidden = true; message.textContent = ''; }
  const controls = card.querySelectorAll('select');
  controls.forEach(control => control.disabled = true);
  try {
    const response = await fetch((document.querySelector('#task-board')?.dataset.projectUrl || window.location.pathname) + '/' + endpoint, {
      method: 'POST', headers: {'Content-Type': 'application/json',
        'X-CSRF-Token': document.querySelector('meta[name="csrf-token"]')?.content || ''},
      body: JSON.stringify({task_id: Number(card.dataset.taskId), [endpoint]: value, expected})
    });
    if (response.redirected || response.status === 401) throw new Error('Сессия завершена. Войдите в аккаунт заново.');
    let result;
    try { result = await response.json(); }
    catch (_) { throw new Error('Сервер вернул неожиданный ответ. Повторите попытку позже.'); }
    if (!result || typeof result !== 'object' || Array.isArray(result)) {
      throw new Error('Сервер вернул неожиданный ответ. Повторите попытку позже.');
    }
    if (!response.ok || result.success !== true) throw new Error(result.error || 'Не удалось сохранить задачу.');
    return result;
  } catch (error) {
    if (error instanceof TypeError) throw new Error('Не удалось связаться с сервером. Проверьте соединение и повторите попытку.');
    throw error;
  } finally {
    delete card.dataset.saving;
    controls.forEach(control => control.disabled = false);
  }
}
function updateProjectMetrics(metrics, deadlineText) {
  if (!metrics) return;
  for (const state of ['todo', 'progress', 'done', 'overdue']) {
    const count = document.querySelector('.metric-' + state + ' strong');
    if (count) count.textContent = metrics[state];
  }
  const percent = document.querySelector('[data-project-progress]');
  const fill = document.querySelector('[data-project-progress-fill]');
  const text = document.querySelector('[data-project-progress-text]');
  if (percent) percent.textContent = metrics.percent + '%';
  if (fill) fill.style.width = metrics.percent + '%';
  if (text) text.textContent = metrics.done + ' из ' + metrics.total + ' задач выполнено';
  const summary = document.querySelector('[data-workspace-task-summary]');
  if (summary) summary.textContent = metrics.done + ' из ' + metrics.total + ' · просрочено ' + metrics.overdue;
  const deadline = document.querySelector('[data-task-deadline]');
  if (deadline && deadlineText) deadline.textContent = deadlineText;
}
async function moveTask(card, target) {
  if (document.querySelector('#task-board')?.dataset.workspace === '1') {
    const select = card.querySelector('.task-status-select');
    const previous = card.dataset.taskState;
    if (previous === target) return;
    try {
      await saveTask(card, 'status', target, previous);
      location.reload();
    } catch (error) {
      card.querySelectorAll('.task-status-select').forEach(control => control.value = previous);
      const message = document.querySelector('#board-status');
      if (message) { message.hidden = false; message.textContent = error.message || 'Не удалось сохранить задачу.'; message.scrollIntoView({block: 'center'}); }
    }
    return;
  }
  const previous = card.closest('.kanban-column').dataset.status;
  const select = card.querySelector('.task-status-select');
  if (previous === target) return;
  try {
    const result = await saveTask(card, 'status', target, previous);
    if (needsBoardRefresh()) { location.reload(); return; }
    window.beforeBoardTaskMove?.(card);
    document.querySelector('.kanban-column[data-status="' + target + '"] .kanban-cards').appendChild(card);
    sortTaskCards(card.parentElement);
    if (select) select.value = target;
    card.classList.toggle('done-card', target === 'done');
    [card.querySelector('.task-deadline'), card.querySelector('.task-detail-deadline')].forEach(deadline => {
      if (!deadline || !result.task_deadline) return;
      deadline.textContent = result.task_deadline.text;
      deadline.classList.toggle('deadline-overdue', result.task_deadline.css === 'deadline-overdue');
      deadline.classList.toggle('deadline-soon', result.task_deadline.css === 'deadline-soon');
    });
    updateDeadlineStrip(result.deadline_tasks);
    updateKanbanCounts(); updateProjectMetrics(result.metrics, result.deadline_text);
    window.boardTaskSaved?.(card, target);
    (result.students || []).forEach(student => {
      const progress = document.querySelector('[data-student-progress="' + student.id + '"]');
      if (progress) progress.textContent = student.done + ' из ' + student.total + ' задач · ' + (student.total ? Math.round(student.done / student.total * 100) : 0) + '%';
    });
    const message = document.querySelector('#board-status');
    if (message) { message.hidden = false; message.textContent = 'Статус задачи сохранён.'; }
  } catch (error) {
    if (select) select.value = previous;
    alert(error.message || 'Проверьте соединение и повторите попытку.');
  }
}
function updateDeadlineStrip(rows) {
  const list = document.querySelector('[data-deadline-list]');
  const strip = document.querySelector('[data-deadline-strip]');
  if (!list || !strip || !Array.isArray(rows)) return;
  list.replaceChildren();
  rows.forEach(row => {
    const item = document.createElement('li');
    const link = document.createElement('a');
    link.href = (document.querySelector('#task-board')?.dataset.projectUrl || window.location.pathname) + '#task-' + row.id;
    link.textContent = row.title + ' — ' + row.text;
    item.appendChild(link); list.appendChild(item);
  });
  strip.hidden = !rows.length;
}
function changeTaskStatus(select) { return moveTask(select.closest('.task-card'), select.value); }
function needsBoardRefresh() {
  // Server-normalized filters/sort are authoritative; never recalculate dates here.
  return document.querySelector('[data-board-refresh]')?.dataset.boardRefresh === '1';
}
function sortTaskCards(container) {
  if (!container) return;
  const ranks = {urgent: 1, high: 2, normal: 3, low: 4};
  const cards = Array.from(container.querySelectorAll('.task-card'));
  cards.sort((a, b) => (ranks[a.dataset.priority] || 3) - (ranks[b.dataset.priority] || 3) ||
    Number(a.dataset.taskId) - Number(b.dataset.taskId));
  cards.forEach(card => container.appendChild(card));
}
async function changePriority(select) {
  const previous = select.dataset.savedValue;
  const card = select.closest('.task-card');
  const next = select.value;
  try {
    await saveTask(card, 'priority', next, previous);
    if (needsBoardRefresh()) { location.reload(); return; }
    window.beforeBoardTaskMove?.(card);
    select.dataset.savedValue = next;
    card.dataset.priority = next;
    const badge = card.querySelector('.task-priority');
    if (badge) {
      badge.className = 'task-priority priority-' + next;
      badge.textContent = {low: 'Низкий', normal: 'Обычный', high: 'Высокий', urgent: 'Срочный'}[next];
    }
    sortTaskCards(card.parentElement);
    const message = document.querySelector('#board-status');
    if (message) { message.hidden = false; message.textContent = 'Приоритет задачи сохранён.'; }
  }
  catch (error) { select.value = previous; alert(error.message || 'Проверьте соединение и повторите попытку.'); }
}
function setupKanban() {
  document.querySelectorAll('.task-priority-select').forEach(select => select.dataset.savedValue = select.value);
  document.querySelectorAll('.task-card').forEach(card => {
    card.addEventListener('dragstart', event => {
      if (card.draggable !== true || card.dataset.saving === '1' || event.target.closest('select,button,input,textarea,a,dialog')) {
        event.preventDefault(); return;
      }
      card.classList.add('dragging');
    });
    card.addEventListener('dragend', () => {
      card.classList.remove('dragging');
      document.querySelectorAll('.drag-over').forEach(column => column.classList.remove('drag-over'));
    });
  });
  document.querySelectorAll('.kanban-column').forEach(column => {
    column.addEventListener('dragover', event => { event.preventDefault(); column.classList.add('drag-over'); });
    column.addEventListener('dragleave', event => { if (!column.contains(event.relatedTarget)) column.classList.remove('drag-over'); });
    column.addEventListener('drop', event => {
      event.preventDefault(); column.classList.remove('drag-over');
      const card = document.querySelector('.dragging');
      if (card && card.dataset.saving !== '1') moveTask(card, column.dataset.status);
    });
  });
  updateKanbanCounts();
}
document.addEventListener('DOMContentLoaded', setupKanban);
