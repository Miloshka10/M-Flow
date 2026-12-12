// Refresh only this version's report. Never replace an in-progress decision.
(() => {
  const panel = document.querySelector('#submission-analysis[data-version-id]');
  if (!panel) return;
  const waiting = panel.querySelector('[data-analysis-pending]');
  if (!waiting) return;
  const link = waiting.querySelector('a');
  let tries = 0;
  async function check() {
    if (!panel.isConnected || ++tries > 24) return;
    if (document.hidden) return setTimeout(check, 5000);
    try {
      const options = {cache: 'no-store', redirect: 'error'};
      const stateResponse = await fetch('/teacher/review/analysis/' + panel.dataset.versionId, options);
      if (stateResponse.ok) {
        const {state} = await stateResponse.json();
        if (state === 'queued' || state === 'running') {
          if (state === 'running') panel.querySelector('[value="resume_analysis"]')?.remove();
          waiting.firstChild.textContent = state === 'queued' ? 'В очереди ' : 'Идёт разбор ';
          return setTimeout(check, 5000);
        }
      }
      const response = await fetch(link.href, options);
      if (!response.ok) return;
      const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
      const updated = doc.getElementById('submission-analysis');
      if (!updated || updated.dataset.versionId !== panel.dataset.versionId) {
        waiting.firstChild.textContent = 'Сдача изменилась. ';
        link.textContent = 'Открыть актуальную работу';
        return;
      }
      const pending = updated.querySelector('[data-analysis-pending]');
      if (!pending) {
        updated.querySelectorAll('script').forEach(node => node.remove());
        for (const slot of document.querySelectorAll('.rc-decision [data-criterion-quote]')) {
          const id = slot.dataset.criterionQuote;
          if (!/^\d+$/.test(id)) continue;
          const quote = doc.querySelector('.rc-decision [data-criterion-quote="' + id + '"]');
          if (quote) slot.replaceChildren(...quote.childNodes);
        }
        panel.replaceChildren(...updated.childNodes);
        panel.dispatchEvent(new Event('analysis-ready'));
        return;
      }
      waiting.firstChild.textContent = pending.firstChild.textContent;
    } catch { /* The manual status link remains usable when offline. */ }
    setTimeout(check, 5000);
  }
  setTimeout(check, 2500);
})();
