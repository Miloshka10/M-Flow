(() => {
  const panel = document.getElementById('submission-analysis');
  const comment = document.getElementById('review-comment');
  if (!panel || !comment) return;

  panel.addEventListener('analysis-ready', bind, {once: true});
  bind();
  function bind() {
    const status = panel.querySelector('[data-suggestion-status]');
    for (const button of panel.querySelectorAll('[data-use-suggestion]')) {
      const text = button.closest('li').querySelector('[data-suggestion-text]').textContent.trim();
      if (!text) continue;
      button.hidden = false;
      button.addEventListener('click', () => {
        if (('\n' + comment.value + '\n').includes('\n' + text + '\n')) {
          status.textContent = 'Эта рекомендация уже в комментарии.';
          comment.focus();
          return;
        }
        const separator = comment.value && !comment.value.endsWith('\n') ? '\n' : '';
        const addition = separator + text;
        if (comment.value.length + addition.length > comment.maxLength) {
          status.textContent = 'Для рекомендации не хватает места. Сократите комментарий.';
          return;
        }
        comment.setRangeText(addition, comment.value.length, comment.value.length, 'end');
        comment.dispatchEvent(new Event('input', { bubbles: true }));
        status.textContent = 'Рекомендация добавлена в черновик.';
        comment.focus();
      });
    }
  }
})();
