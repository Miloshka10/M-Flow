/* Native disclosures also work without JS. Tab follows ordinary links. */
document.addEventListener('DOMContentLoaded', () => {
  const panels = [...document.querySelectorAll('.main-header details')];
  const summary = panel => panel.querySelector('summary');
  function close(panel, restore = false) {
    panel.open = false;
    summary(panel).setAttribute('aria-expanded', 'false');
    if (restore) summary(panel).focus();
  }
  panels.forEach(panel => {
    summary(panel).setAttribute('aria-expanded', String(panel.open));
    panel.addEventListener('toggle', () => {
      summary(panel).setAttribute('aria-expanded', String(panel.open));
      if (panel.open) panels.filter(other => other !== panel).forEach(other => close(other));
    });
  });
  document.addEventListener('click', event => {
    panels.filter(panel => panel.open && !panel.contains(event.target)).forEach(panel => close(panel));
  });
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    panels.filter(panel => panel.open).forEach(panel => { close(panel, true); event.preventDefault(); });
  });
  document.addEventListener('focusin', event => {
    panels.filter(panel => panel.open && !panel.contains(event.target)).forEach(panel => close(panel));
  });
  window.matchMedia('(max-width: 800px)').addEventListener('change', () => {
    panels.forEach(panel => close(panel, panel.open && panel.contains(document.activeElement)));
  });
  const finish = document.querySelector('.ui-finish-navigation');
  if (finish && finish.previousElementSibling?.matches('.project-navigation')) {
    const nav = finish.previousElementSibling;
    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'project-sections-toggle secondary';
    toggle.textContent = 'Разделы проекта';
    nav.id = 'project-sections';
    toggle.setAttribute('aria-controls', nav.id);
    nav.before(toggle);
    const narrow = window.matchMedia('(max-width: 650px)');
    function setExpanded(expanded) {
      toggle.setAttribute('aria-expanded', String(expanded));
      if (!expanded && nav.contains(document.activeElement)) toggle.focus();
    }
    toggle.addEventListener('click', () => setExpanded(toggle.getAttribute('aria-expanded') !== 'true'));
    narrow.addEventListener('change', () => setExpanded(!narrow.matches));
    setExpanded(!narrow.matches);
  }

  // Task fragments can change the active tab only on the overview itself.
  function syncProjectTab() {
    const overview = document.querySelector('[data-project-tab="overview"]');
    const tasks = document.querySelector('[data-project-tab="tasks"]');
    if (!overview || !tasks || ![overview, tasks].some(link => link.hasAttribute('aria-current'))) return;
    if (location.pathname !== overview.pathname) return;
    const onTasks = location.hash.startsWith('#task-');
    overview.toggleAttribute('aria-current', !onTasks);
    tasks.toggleAttribute('aria-current', onTasks);
    (onTasks ? tasks : overview).setAttribute('aria-current', 'page');
  }
  syncProjectTab();
  window.addEventListener('hashchange', syncProjectTab);
});
