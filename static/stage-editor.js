/* The server owns the shared draft. Tab recovery only stores text for the
   current user, session, project and stage. Saving is always explicit. */
window.stageTextDraft = function stageTextDraft(form) {
  'use strict';
  if (!form.dataset.stageDraft || !form.dataset.draftScope) return null;
  const revision = form.elements.namedItem('revision');
  const criteriaVersion = form.elements.namedItem('criteria_version')?.value || '';
  const key = 'mflow-stage-v2:' + form.dataset.draftScope;
  const legacy = 'mflow-stage-draft-v1:' + form.dataset.stageDraft;
  const archive = key + ':earlier';
  const fields = [...form.querySelectorAll('textarea[name=result], input[name=presentation_url], textarea[name^=evidence_note_]')];
  const upload = form.querySelector('input[name=attachments]');
  const fieldsNow = () => Object.fromEntries(fields.map(field => [field.name, field.value]));
  let saved = fieldsNow();
  let pending = false;
  let preserve = false;
  let message = '';
  let state = 'local';
  let update;
  const changed = () => form.dataset.draftUnsaved === '1' || fields.some(field => field.value !== saved[field.name]);
  const hasFiles = () => Boolean(upload?.files.length);
  const dirty = () => pending || changed() || hasFiles();
  const open = () => {
    const details = form.closest('details.pw-editor');
    if (details) details.open = true;
  };

  function readDraft(id) {
    try {
      const item = JSON.parse(sessionStorage.getItem(id));
      return item && typeof item.revision === 'string' && item.values && typeof item.values === 'object' ? item : null;
    } catch { return null; }
  }

  function storeText() {
    try {
      if (preserve) throw new Error();
      if (changed()) {
        sessionStorage.setItem(key, JSON.stringify({revision:revision.value, criteriaVersion, values:fieldsNow()}));
        return 'Текст сохранён в этой вкладке.';
      }
      sessionStorage.removeItem(key);
      return '';
    } catch {
      return 'Не удалось сохранить текст в этой вкладке. Сохраните черновик в проекте.';
    }
  }

  function assign(values) {
    for (const field of fields) {
      const text = values[field.name];
      if (typeof text === 'string' && text.length <= field.maxLength) field.value = text;
    }
  }

  // Never apply content from a different revision or a changed set of criteria.
  // Offer a selectable copy, even if a field no longer exists in the live form.
  function showEarlier(item) {
    const differences = Object.entries(item.values).filter(([name, value]) =>
      /^(result|presentation_url|evidence_note_[0-9]+)$/.test(name) &&
      typeof value === 'string' && value.trim() && value.length <= 5000 && value.trim() !== saved[name]?.trim());
    if (!differences.length) return;
    const panel = document.createElement('details');
    panel.className = 'stage-recovery';
    const title = document.createElement('summary');
    title.textContent = 'Сохранился текст из другой версии';
    const hint = document.createElement('p');
    hint.textContent = 'В редакторе текущая версия. Скопируйте нужные фрагменты из этой вкладки.';
    panel.append(title, hint);
    for (const [name, value] of differences) {
      const label = document.createElement('strong');
      label.textContent = name === 'result' ? 'Результат' : name === 'presentation_url' ? 'Презентация' : 'Пояснение к критерию';
      const text = document.createElement('pre');
      text.tabIndex = 0;
      text.textContent = value;
      const copy = document.createElement('button');
      copy.type = 'button';
      copy.className = 'secondary';
      copy.textContent = 'Скопировать';
      copy.addEventListener('click', async () => {
        try {
          await navigator.clipboard.writeText(value);
          copy.textContent = 'Скопировано';
        } catch {
          const range = document.createRange();
          range.selectNodeContents(text);
          const selection = window.getSelection();
          selection.removeAllRanges();
          selection.addRange(range);
          copy.textContent = 'Текст выделен';
        }
      });
      panel.append(label, text, copy);
    }
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'secondary';
    remove.textContent = 'Удалить эту копию';
    remove.addEventListener('click', () => {
      if (!window.confirm('Удалить старую копию из этой вкладки? Текст проекта сохранится.')) return;
      try {
        sessionStorage.removeItem(archive);
        if (preserve) {
          sessionStorage.removeItem(key);
          sessionStorage.removeItem(legacy);
          preserve = false;
          if (changed()) storeText();
        }
      } catch { return; }
      panel.remove();
      fields[0].focus();
    });
    panel.append(remove);
    form.before(panel);
    open();
  }

  const original = readDraft(key);
  const recovery = original || readDraft(legacy);
  const rejected = form.dataset.draftUnsaved === '1';
  if (recovery && (!original || recovery.revision !== revision.value || recovery.criteriaVersion !== criteriaVersion)) {
    try {
      sessionStorage.setItem(archive, JSON.stringify(recovery));
      sessionStorage.removeItem(original ? key : legacy);
    } catch { preserve = true; }
    showEarlier(recovery);
  } else {
    const last = readDraft(archive);
    if (last) showEarlier(last);
    if (recovery && !rejected) {
      assign(recovery.values);
      if (changed()) {
        open();
        message = 'Текст восстановлен. Если были вложения, выберите их заново.';
      }
    }
  }
  if (rejected) message = storeText();

  function inputMessage() {
    state = 'local';
    message = storeText();
    if (hasFiles()) message += (message ? ' ' : '') + 'Файлы будут загружены при отправке.';
  }

  async function saveText(fromButton = false) {
    if (pending) return;
    const note = form.querySelector('.form-unsaved-note');
    const actions = form.querySelector('.stage-actions');
    // Keep the live region beside the control used on long mobile forms.
    if (fromButton && note.getBoundingClientRect().top < 0) actions.after(note);
    if (!fromButton && note.previousElementSibling === actions) form.prepend(note);
    const buttons = [...form.querySelectorAll('button[name=action]:enabled')];
    const submitted = fieldsNow();
    const data = new URLSearchParams(submitted);
    for (const name of ['csrf_token', 'number', 'revision', 'criteria_version']) {
      const input = form.elements.namedItem(name);
      if (input) data.set(name, input.value);
    }
    data.set('action', 'save');
    pending = true;
    form.setAttribute('aria-busy', 'true');
    buttons.forEach(button => { button.disabled = true; });
    message = 'Сохраняем черновик…';
    state = 'pending';
    update();
    const abort = new AbortController();
    const timeout = setTimeout(() => abort.abort(), 20000);
    try {
      const response = await fetch(form.getAttribute('action'), {
        method:'POST', body:data, credentials:'same-origin', redirect:'error',
        signal:abort.signal, headers:{'X-M-Flow-Draft':'1', 'Accept':'application/json'}
      });
      if (!response.headers.get('content-type')?.includes('application/json')) {
        message = 'Сохранение не подтверждено. Проверьте вход в M-Flow в другой вкладке.';
        state = 'error';
        return;
      }
      const result = await response.json();
      if (!response.ok || !/^\d+$/.test(result.revision)) {
        message = result.error || 'Сохранение не подтверждено. Проверьте проект.';
        state = 'error';
        return;
      }
      revision.value = result.revision;
      saved = submitted;
      form.dataset.draftUnsaved = '0';
      if (changed()) {
        // Typing continued while the save request was in flight.
        inputMessage();
      } else {
        storeText();
        state = 'saved';
        message = result.message + (hasFiles() ? ' Файлы выбраны и ждут отправки.' : '');
      }
    } catch {
      message = 'Сохранение не подтверждено. Проверьте соединение и повторите попытку.';
      state = 'error';
    } finally {
      clearTimeout(timeout);
      pending = false;
      buttons.forEach(button => { button.disabled = false; });
      form.removeAttribute('aria-busy');
      update();
    }
  }

  return {
    connect(notify) {
      update = notify;
      if (!window.fetch || !window.AbortController) return;
      form.addEventListener('submit', event => {
        if (event.defaultPrevented) return;
        if (pending) { event.preventDefault(); return; }
        if (event.submitter?.value !== 'save') return;
        event.preventDefault();
        saveText(true);
      });
      form.addEventListener('keydown', event => {
        if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey &&
            (event.code === 'KeyS' || event.key.toLowerCase() === 's') && !event.isComposing) {
          event.preventDefault();
          if (!pending && !event.repeat && form.reportValidity()) saveText();
        }
      });
    },
    dirty,
    update(event) {
      // Text inputs also fire change on blur. The value was handled on input.
      // Re-rendering a saved banner on blur can move a button during its click.
      if ((event.type === 'input' && fields.includes(event.target)) || event.target === upload) inputMessage();
    },
    get announce() { return Boolean(message); },
    get message() { return message; },
    get state() { return state; }
  };
};

/* Read the current form locally. Native submission remains the only send path. */
document.addEventListener('DOMContentLoaded', () => {
  if (typeof HTMLDialogElement === 'undefined' || !HTMLDialogElement.prototype.showModal) return;
  for (const form of document.querySelectorAll('form[data-stage-draft]')) {
    const field = form.elements.namedItem('result');
    const attach = form.elements.namedItem('attachments');
    const save = form.querySelector('button[value=save]');
    const send = form.querySelector('button[value=submit]');
    const actions = form.querySelector('.stage-actions');
    const preview = document.createElement('button');
    preview.type = 'button';
    preview.className = 'stage-preview-button';
    preview.textContent = 'Предпросмотр';
    preview.setAttribute('aria-haspopup','dialog');
    const row = document.createElement('div');
    row.className = 'stage-text-tools';
    const shortcut = document.createElement('span');
    shortcut.textContent = (navigator.platform.includes('Mac') ? '⌘ S' : 'Ctrl + S') + ' · Сохранить';
    save.setAttribute('aria-keyshortcuts', 'Control+S Meta+S');
    row.append(shortcut, preview);
    field.closest('label').after(row);
    const dialog = document.createElement('dialog');
    dialog.className = 'stage-preview';
    dialog.setAttribute('aria-label', 'Предпросмотр сдачи');
    document.body.append(dialog);
    function block(tag, content, parent = dialog) {
      const node = document.createElement(tag);
      node.textContent = content;
      parent.append(node);
      return node;
    }
    function closeAndEdit() {
      dialog.close();
      field.focus();
    }
    preview.addEventListener('click', () => {
      dialog.replaceChildren();
      const header = block('header', '');
      block('h2', 'Предпросмотр сдачи', header);
      const close = block('button', 'Закрыть', header);
      close.type = 'button';
      close.className = 'secondary';
      close.addEventListener('click', () => dialog.close());
      const content = block('section', '');
      const number = form.elements.namedItem('number').value;
      block('h3', 'Этап ' + number, content);
      block('p', field.value.trim() || 'Результат ещё не заполнен.', content);
      const url = form.elements.namedItem('presentation_url')?.value.trim();
      if (url) {
        block('h3', 'Ссылка на презентацию', content);
        block('p', url, content);
      }
      const files = [...attach.files];
      if (files.length) {
        block('h3', 'Файлы · ' + files.length, content);
        const list = block('ul', '', content);
        for (const file of files) block('li', file.name + ' · ' + Math.ceil(file.size / 1024) + ' КБ', list);
      }
      const criteria = form.querySelectorAll('.criterion-fields');
      if (criteria.length) block('h3', 'Подтверждения по критериям', content);
      for (const item of criteria) {
        const note = item.querySelector('textarea').value.trim();
        const file = files[Number(item.querySelector('select').value) - 1];
        block('strong', item.querySelector('legend').textContent, content);
        const line = [note, file?.name].filter(Boolean).join(' · ');
        block('p', line || 'Без пояснения и файла', content);
      }
      const hint = form.querySelector('.attachment-error:not([hidden])');
      if (hint) block('p', hint.textContent, content).className = 'preview-warning';
      const footer = block('footer', '');
      const edit = block('button', 'К тексту', footer);
      edit.type = 'button';
      edit.className = 'secondary';
      edit.addEventListener('click', closeAndEdit);
      if (number === '5' && !url) block('p', 'Для отправки нужна ссылка на презентацию.', content).className = 'preview-warning';
      if (send.disabled && form.getAttribute('aria-busy') !== 'true') {
        block('p', 'Чтобы отправить работу, подключите учителя к проекту.', content).className = 'preview-warning';
      }
      if (field.value.trim() && (number !== '5' || url) && !hint && !send.disabled) {
        const finish = block('button', 'К отправке', footer);
        finish.type = 'button';
        finish.addEventListener('click', () => {
          dialog.close();
          actions.scrollIntoView({block:'center'});
          send.focus({preventScroll:true});
        });
      }
      dialog.showModal();
      content.scrollTop = 0;
    });
  }
});
