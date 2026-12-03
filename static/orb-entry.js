// The dial responds to editing without measuring or retaining credential values.
(() => {
  const wheel = document.getElementById('orb-wheel');
  const form = document.querySelector('#orb-entry form');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  let angle = 0;
  form.addEventListener('input', () => {
    if (reduced.matches || document.documentElement.dataset.animations === 'off') return;
    angle += 6;
    wheel.style.transform = 'rotate(' + angle + 'deg)';
  });
})();
