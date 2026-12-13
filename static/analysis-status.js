// Only GET the status and the requested version. Never replace the decision form.
(() => {
  const panel = document.querySelector('#submission-analysis[data-version-id]');
  const waiting = panel?.querySelector('[data-analysis-pending]');
  if (!waiting) return;
  const link = waiting.querySelector('a');
  const label = text => { waiting.firstChild.textContent = text + ' '; };
  const options = {cache: 'no-store', redirect: 'error'};
  let attempts = 0;
  let timer = null;
  let busy = false;
  let complete = false;

  function schedule(delay) {
    clearTimeout(timer);
    if (complete || busy || document.hidden || !panel.isConnected) return;
    if (attempts >= 24) {
      label('Автообновление остановлено. Проверьте статус вручную.');
      return;
    }
    timer = setTimeout(check, delay);
  }
  function changed() {
    complete = true;
    label('Сдача изменилась или стала недоступна.');
    link.textContent = 'Открыть актуальную работу';
  }
  async function check() {
    if (complete || document.hidden || busy || !panel.isConnected) return;
    busy = true;
    attempts++;
    try {
      const stateResponse = await fetch('/teacher/review/analysis/' + panel.dataset.versionId, options);
      if ([403, 404].includes(stateResponse.status)) return changed();
      if (!stateResponse.ok) throw new Error('status');
      const {state} = await stateResponse.json();
      if (state === 'queued' || state === 'running') {
        if (state === 'running') panel.querySelector('[value="resume_analysis"]')?.remove();
        label(state === 'queued' ? 'В очереди' : 'Идёт разбор');
        return;
      }
      const response = await fetch(link.href, options);
      if (!response.ok) throw new Error('result');
      const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
      const updated = doc.getElementById('submission-analysis');
      if (!updated || updated.dataset.versionId !== panel.dataset.versionId) return changed();
      const pending = updated.querySelector('[data-analysis-pending]');
      if (pending) {
        label(pending.firstChild.textContent.trim());
        return;
      }
      updated.querySelectorAll('script').forEach(node => node.remove());
      for (const slot of document.querySelectorAll('.rc-decision [data-criterion-quote]')) {
        const id = slot.dataset.criterionQuote;
        if (!/^\d+$/.test(id)) continue;
        const quote = doc.querySelector('.rc-decision [data-criterion-quote="' + id + '"]');
        if (quote) slot.replaceChildren(...quote.childNodes);
      }
      panel.replaceChildren(...updated.childNodes);
      complete = true;
      panel.dispatchEvent(new Event('analysis-ready'));
    } catch {
      label('Не удалось получить статус. Повторим автоматически.');
    } finally {
      busy = false;
      schedule(5000);
    }
  }
  document.addEventListener('visibilitychange', () => schedule(250));
  window.addEventListener('online', () => schedule(250));
  schedule(2500);
})();
