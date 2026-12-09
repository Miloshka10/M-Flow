/* Validate stage files and show their names in criterion fields. */
document.addEventListener('DOMContentLoaded', () => {
  'use strict';
  for (const upload of document.querySelectorAll('input[name="attachments"][data-file-count]')) {
    const message = upload.form.querySelector('.attachment-error');
    upload.form.addEventListener('submit', event => {
      if (event.submitter?.value !== 'submit') return;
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
      if (!error) return;
      event.preventDefault();
      message.hidden = false;
      message.textContent = error;
      upload.focus();
    });
    upload.addEventListener('change', () => {
      message.hidden = true;
      message.textContent = '';
    });
    const criteria = [...upload.form.querySelectorAll('[data-criterion-upload]')];
    if (!criteria.length) continue;
    const syncFiles = () => {
      for (const select of criteria) {
        const prior = select.value;
        while (select.options.length > 1) select.remove(1);
        [...upload.files].filter(file => file.name).forEach((file, index) => {
          select.add(new Option(file.name, String(index + 1)));
        });
        select.value = [...select.options].some(option => option.value === prior) ? prior : '';
      }
    };
    upload.addEventListener('change', () => {
      for (const select of criteria) select.value = '';
      syncFiles();
    });
    syncFiles();
  }
});
