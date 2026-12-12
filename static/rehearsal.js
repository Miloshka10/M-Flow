(() => {
  const start = document.querySelector('[data-practice-start]');
  const dialog = document.querySelector('#practice');
  if (!start || !dialog?.showModal) return;
  const points = [...document.querySelectorAll('.prep-form .prep-point')];
  const clock = dialog.querySelector('time');
  const next = dialog.querySelector('[data-next]');
  const prev = dialog.querySelector('[data-prev]');
  const pause = dialog.querySelector('[data-pause]');
  let index, elapsed, since, interval;
  function tick() {
    const seconds = Math.floor((elapsed + (since === null ? 0 : performance.now() - since)) / 1000);
    clock.textContent = [Math.floor(seconds / 60), seconds % 60].map(n => String(n).padStart(2, '0')).join(':');
  }
  function show() {
    const point = points[index];
    dialog.querySelector('h2').textContent = (index + 1) + ' / ' + points.length + ' · ' + point.querySelector('h3').textContent;
    dialog.querySelector('[data-text]').textContent = point.querySelector('textarea').value.trim() || point.querySelector('label').textContent;
    prev.disabled = index === 0;
    next.textContent = index === points.length - 1 ? 'Завершить' : 'Дальше';
    dialog.querySelector('[data-text]').scrollTop = 0;
  }
  function stop() {
    if (since !== null) elapsed += performance.now() - since;
    since = null;
    clearInterval(interval);
    tick();
    pause.textContent = 'Продолжить';
  }
  function run() {
    since = performance.now();
    interval = setInterval(tick, 250);
    pause.textContent = 'Пауза';
  }
  start.hidden = false;
  start.addEventListener('click', () => {
    index = elapsed = 0;
    run();
    tick();
    show();
    dialog.showModal();
    next.focus();
  });
  pause.addEventListener('click', () => since === null ? run() : stop());
  next.addEventListener('click', () => {
    if (index + 1 === points.length) dialog.close();
    else { index++; show(); }
  });
  prev.addEventListener('click', () => { if (index > 0) { index--; show(); } });
  dialog.addEventListener('close', () => {
    stop();
    document.querySelector('[data-practice-duration]').textContent = 'Время репетиции · ' + clock.textContent;
    start.focus();
  });
  document.addEventListener('visibilitychange', () => { if (document.hidden && dialog.open) stop(); });
})();
