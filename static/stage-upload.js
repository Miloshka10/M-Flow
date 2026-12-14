/* Validate stage files and show their names in criterion fields. */
document.addEventListener('DOMContentLoaded', () => {
  'use strict';
  for (const upload of document.querySelectorAll('input[name="attachments"][data-file-count]')) {
    const message = upload.form.querySelector('.attachment-error');
    function validate() {
      const files = [...upload.files];
      const oversized = files.find(file => file.size > Number(upload.dataset.fileLimit));
      const empty = files.find(file => file.size === 0);
      let error = '';
      if (files.length > Number(upload.dataset.fileCount)) error = 'Выберите не больше четырёх файлов.';
      else if (oversized) error = `Файл «${oversized.name}» превышает 2 МБ. Замените или уменьшите его.`;
      else if (empty) error = `Файл «${empty.name}» пуст. Выберите другой файл.`;
      else if (files.reduce((size, file) => size + file.size, 0) > Number(upload.dataset.totalLimit)) {
        error = 'Суммарный размер файлов превышает 6 МБ. Уменьшите вложения.';
      }
      const names = files.map(file => file.name.trim().normalize('NFC').toLowerCase());
      if (!error && new Set(names).size !== files.length) error = 'Имена вложений в одной сдаче должны различаться.';
      message.hidden = !error;
      message.textContent = error;
      return !error;
    }

    upload.form.addEventListener('submit', event => {
      if (event.submitter?.value !== 'submit' || validate()) return;
      event.preventDefault();
      upload.focus();
    });

    const criteria = [...upload.form.querySelectorAll('[data-criterion-upload]')];
    const panel = document.createElement('div');
    panel.className = 'stage-files';
    upload.closest('label').after(panel);
    const editable = typeof DataTransfer === 'function' && 'items' in DataTransfer.prototype
      && Boolean(Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'files')?.set);

    if (editable) {
      const area = upload.closest('label');
      area.addEventListener('dragover', event => {
        if (!event.dataTransfer.types.includes('Files')) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = 'copy';
        area.classList.add('receiving-files');
      });
      area.addEventListener('dragleave', event => {
        if (!area.contains(event.relatedTarget)) area.classList.remove('receiving-files');
      });
      area.addEventListener('drop', event => {
        area.classList.remove('receiving-files');
        if (!event.dataTransfer.files.length) return;
        event.preventDefault();
        // Keep the existing order and the evidence selected for each criterion.
        replaceFiles([...upload.files, ...event.dataTransfer.files]);
      });
    }

    // The server identifies evidence by its position in the submitted file list.
    function replaceFiles(files, removedIndex = -1) {
      const transfer = new DataTransfer();
      for (const file of files) transfer.items.add(file);
      upload.files = transfer.files;
      if (removedIndex >= 0) {
        for (const select of criteria) {
          const index = Number(select.value) - 1;
          if (index === removedIndex) select.value = '';
          if (index > removedIndex) select.value = String(index);
        }
      }
      renderFiles();
      validate();
      upload.dispatchEvent(new Event('input', {bubbles: true}));
    }

    function fileButton(text, click) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'secondary';
      button.textContent = text;
      button.addEventListener('click', click);
      return button;
    }

    function renderFiles() {
      const files = [...upload.files];
      panel.replaceChildren();
      for (const select of criteria) {
        const prior = select.value;
        while (select.options.length > 1) select.remove(1);
        files.forEach((file, index) => select.add(new Option(file.name, String(index + 1))));
        select.value = Number(prior) <= files.length ? prior : '';
      }
      if (!files.length) return;
      const summary = document.createElement('strong');
      const size = files.reduce((total, file) => total + file.size, 0);
      summary.textContent = `Файлы · ${files.length} из ${upload.dataset.fileCount} · ${Math.ceil(size / 1024)} КБ`;
      panel.append(summary);
      files.forEach((file, index) => {
        const item = document.createElement('div');
        const name = document.createElement('span');
        name.textContent = file.name + ' · ' + Math.ceil(file.size / 1024) + ' КБ';
        const mode = document.createElement('small');
        const ext = file.name.includes('.') ? file.name.split('.').pop().trim().toLowerCase() : '';
        const text = upload.dataset.textTypes.split(' ').includes(ext);
        const image = upload.dataset.imageTypes.split(' ').includes(ext);
        mode.textContent = ext === 'pdf' ? 'PDF · текст или распознавание скана'
          : image ? 'Изображение · распознавание текста'
          : text ? 'Документ · извлечение текста' : 'Оригинал для скачивания';
        name.append(mode);
        item.append(name);
        if (editable) {
          const remove = fileButton('Убрать', () => {
            replaceFiles(files.filter((_, position) => position !== index), index);
            (panel.querySelectorAll('div button')[index] || upload).focus();
          });
          remove.setAttribute('aria-label', 'Убрать ' + file.name);
          item.append(remove);
        }
        panel.append(item);
      });
      if (editable && files.length < Number(upload.dataset.fileCount)) {
        panel.append(fileButton('Добавить ещё', () => {
          const picker = document.createElement('input');
          picker.type = 'file';
          picker.multiple = true;
          picker.addEventListener('change', () => {
            if (picker.files.length) replaceFiles([...files, ...picker.files]);
          });
          picker.click();
        }));
      }
    }

    upload.addEventListener('change', () => {
      for (const select of criteria) select.value = '';
      renderFiles();
      validate();
    });
    window.addEventListener('pageshow', renderFiles);
    renderFiles();
  }
});
