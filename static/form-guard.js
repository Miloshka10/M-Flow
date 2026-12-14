/* Guard edits. Recover only explicitly permitted text, never files, decisions or tokens. */
const reviewPrefix = 'mflow-review-draft-v1:';

function reviewCommentDraft(form) {
  const scope = form.dataset.commentDraft;
  if (!scope) return null;
  const key = reviewPrefix + scope;
  const field = form.elements.namedItem('teacher_comment');
  const count = form.querySelector('[data-comment-length]');
  let saved = false;
  let message = '';
  const updateCount = () => {
    if (count) count.textContent = field.value.length + ' / ' + field.maxLength;
  };
  function save() {
    saved = false;
    message = '';
    try {
      if (field.value) {
        sessionStorage.setItem(key, field.value);
        saved = true;
        message = 'Комментарий сохранён в этой вкладке.';
      } else {
        sessionStorage.removeItem(key);
      }
    } catch { message = 'Не удалось сохранить черновик в этой вкладке.'; }
    updateCount();
  }
  if (form.dataset.draftUnsaved === '1') {
    save();
  } else {
    try {
      const value = sessionStorage.getItem(key);
      if (!field.value && value && value.length <= field.maxLength) {
        field.value = value;
        saved = true;
        message = 'Комментарий восстановлен из этой вкладки.';
      }
    } catch { /* The regular unload warning still works. */ }
    updateCount();
  }
  return {
    update(event) { if (event.target === field) save(); },
    get message() { return message; },
    get savedComment() { return saved; },
  };
}

document.addEventListener('DOMContentLoaded', () => {
  'use strict';
  const decided = document.querySelector?.('[data-decided-draft]')?.dataset.decidedDraft;
  if (decided) {
    try { sessionStorage.removeItem(reviewPrefix + decided); } catch { /* unavailable */ }
  }
  const forms = [...document.querySelectorAll('[data-guard-draft]')];
  if (!forms.length) return;
  let submitting = null;
  const snapshot = (form, skipComment = false) => JSON.stringify([...form.querySelectorAll('input,textarea,select')]
    .filter(field => !skipComment || field.name !== 'teacher_comment')
    .filter(field => !['hidden','submit','button','password'].includes(field.type) && !field.disabled)
    .map(field => [field.name, field.type === 'checkbox' || field.type === 'radio' ? field.checked : field.value]));
  const records = forms.map(form => {
    const baseline = snapshot(form);
    const review = form.dataset.commentDraft;
    const decisions = review ? snapshot(form, true) : null;
    const draft = reviewCommentDraft(form) || window.stageTextDraft?.(form);
    const note = document.createElement('p');
    note.className = 'form-unsaved-note';
    note.setAttribute('role', 'status'); note.hidden = true; form.prepend(note);
    const dirty = draft?.dirty || (() => form.dataset.draftUnsaved === '1' || snapshot(form) !== baseline);
    const update = event => {
      if (event) draft?.update(event);
      note.hidden = !dirty() && !draft?.announce;
      if (draft?.state) note.dataset.state = draft.state;
      const message = review && decisions !== snapshot(form, true)
        ? 'Есть несохранённые изменения в решении.'
        : draft?.message || 'Есть несохранённые изменения.';
      if (note.textContent !== message) note.textContent = message;
    };
    draft?.connect?.(update);
    form.addEventListener('input', update); form.addEventListener('change', update); update();
    // A saved comment survives switching between reviews. Changes to criteria,
    // uploaded files, advance settings or rejected decisions still need a warning.
    const needsWarning = () => dirty() && !(draft?.savedComment && form.dataset.draftUnsaved !== '1'
      && snapshot(form, true) === decisions);
    return {form, dirty: needsWarning, update};
  });
  document.addEventListener('submit', event => {
    if (!event.defaultPrevented && forms.includes(event.target)) submitting = event.target;
  });
  window.addEventListener('beforeunload', event => {
    if (!records.some(record => record.form !== submitting && record.dirty())) return;
    submitting = null; event.preventDefault(); event.returnValue = '';
  });
  window.addEventListener('pageshow', () => { submitting = null; records.forEach(record => record.update()); });
});
