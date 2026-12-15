import { createOrbitScene, observeOrbitAppearance } from './linear-orbit.js?v=20261111-orbit';

const statusName = s => ({done:'Этап принят',review:'На проверке',returned:'На доработке',progress:'В работе',locked:'Пока закрыт'}[s]);
const figure = document.querySelector('[data-orbit]');
let scene, stages, initialStage, currentStage, currentTab, taskModule;
const validTabs = ['result', 'tasks', 'history'];

function availableStage(index) {
  return Number.isInteger(index) && stages[index] && stages[index].status !== 'locked';
}

function rememberSelection(key, value) {
  const url = new URL(location.href);
  url.searchParams.set(key, value);
  history.pushState(null, '', url);
}

function selectStage(index, navigate = true) {
  if (!availableStage(index) || (navigate && index === currentStage)) return;
  currentStage = index;
  updateStageScopes(index);
  document.querySelectorAll('[data-stage-panel],[data-stage-info],[data-stage-quick]').forEach(el => {
    el.hidden = Number(el.dataset.stagePanel ?? el.dataset.stageInfo ?? el.dataset.stageQuick) !== index;
  });
  document.querySelectorAll('[data-stage-link]').forEach(el => el.setAttribute('aria-current', Number(el.dataset.stageLink) === index ? 'step' : 'false'));
  document.querySelectorAll('[data-tab]').forEach(link => {
    const url = new URL(link.href, location.href);
    url.searchParams.set('stage', index + 1);
    link.href = url.pathname + url.search;
  });
  scene.update({selected:index});
  if (navigate) rememberSelection('stage', index + 1);
}

function selectTab(name, navigate = true) {
  if (!validTabs.includes(name)) name = 'result';
  if (navigate && name === currentTab) return;
  currentTab = name;
  document.querySelectorAll('[data-tab-panel]').forEach(el => { el.hidden = el.dataset.tabPanel !== name; });
  document.querySelectorAll('[data-tab]').forEach(link => {
    if (link.dataset.tab === name) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  document.querySelectorAll('a[data-stage-link]').forEach(link => {
    const url = new URL(link.href, location.href);
    url.searchParams.set('tab', name);
    link.href = url.pathname + url.search;
  });
  if (navigate) rememberSelection('tab', name);
  if (name === 'tasks') showTasks();
}

function restoreView() {
  const params = new URL(location.href).searchParams;
  const value = params.get('stage');
  const index = /^[1-5]$/.test(value) ? Number(value) - 1 : initialStage;
  selectStage(availableStage(index) ? index : initialStage, false);
  selectTab(params.get('tab'), false);
}

if(figure){
  stages=JSON.parse(figure.dataset.stages);
  initialStage = currentStage = Number(figure.dataset.selected);
  const accepted=stages.findIndex(s=>s.status!=='done');
  const completed=accepted<0?5:accepted;
  const active=completed<5&&stages[completed].status!=='locked'?completed:-1;
  const pause=figure.querySelector('[data-pause-orbit]'),reset=figure.querySelector('[data-reset-orbit]');
  const nodes=[...figure.querySelectorAll('[data-node]')],detail=figure.querySelector('[data-orbit-detail]');
  let paused = false;
  let orbitAppearance;
  scene=createOrbitScene(figure.querySelector('canvas'),{accepted:completed,active,selected:currentStage,seed:Number(figure.dataset.seed),paused,hovered:-1},{
    onProject(points){nodes.forEach(node=>{const p=points.find(p=>p.index===Number(node.dataset.node));node.hidden=!p;if(p){node.style.transform=`translate(${p.x-18}px,${p.y-18}px)`;node.style.zIndex=String(Math.round(p.depth)+500);}});},
    onViewChange(changed){reset.disabled=!changed;}
  });
  const hover=index=>{scene.update({hovered:index});detail.hidden=index<0;detail.textContent=index>=0?`${stages[index].name} · ${statusName(stages[index].status)}`:'';};
  nodes.forEach(node=>{const i=Number(node.dataset.node);node.addEventListener('pointerenter',()=>hover(i));node.addEventListener('pointerleave',()=>hover(-1));node.addEventListener('focus',()=>hover(i));node.addEventListener('blur',()=>hover(-1));node.addEventListener('click',()=>selectStage(i));});
  reset.addEventListener('click',()=>scene.reset());
  const motion = () => {
    const {theme, reduced} = orbitAppearance;
    pause.disabled = reduced;
    pause.setAttribute('aria-pressed', String(paused || reduced));
    pause.setAttribute('aria-label', reduced ? 'Движение отключено в настройках' :
      paused ? 'Включить движение структуры' : 'Приостановить движение структуры');
    pause.textContent = paused || reduced ? 'Движение' : 'Пауза';
    scene.update({theme, paused, reduced});
  };
  pause.addEventListener('click', () => { paused = !paused; motion(); });
  const stopAppearance = observeOrbitAppearance(appearance => {
    orbitAppearance = appearance;
    motion();
  });
  document.querySelectorAll('[data-stage-link]').forEach(el=>el.addEventListener('click',e=>{if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;e.preventDefault();selectStage(Number(el.dataset.stageLink));}));
  document.querySelectorAll('[data-tab]').forEach(el=>el.addEventListener('click',e=>{if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;e.preventDefault();selectTab(el.dataset.tab);}));
  addEventListener('popstate', restoreView);
  restoreView();
  // Keep native back/forward caching usable; only dispose when the document is discarded.
  addEventListener('pagehide', event => {
    if (!event.persisted) {
      stopAppearance();
      scene.dispose();
    }
  });
}

const dialog=document.querySelector('.ln-nav-dialog');
const opener=document.querySelector('[data-open-nav]');
opener?.addEventListener('click',()=>dialog.showModal());
dialog?.querySelector('[data-close-nav]').addEventListener('click',()=>dialog.close());
dialog?.addEventListener('click',e=>{if(e.target===dialog)dialog.close();if(e.target.closest('[data-stage-link]'))dialog.close();});
dialog?.addEventListener('close',()=>opener.focus({preventScroll:true}));

const focusButton = document.querySelector('.studio-focus');
if (focusButton) {
  const desk = focusButton.closest('.student-studio');
  const setFocusMode = enabled => {
    desk.classList.toggle('focus-mode', enabled);
    focusButton.setAttribute('aria-pressed', String(enabled));
  };
  focusButton.hidden = false;
  try { setFocusMode(sessionStorage.getItem('mflow-desk-focus') === '1'); } catch {}
  focusButton.addEventListener('click', () => {
    const enabled = !desk.classList.contains('focus-mode');
    setFocusMode(enabled);
    try { sessionStorage.setItem('mflow-desk-focus', enabled ? '1' : '0'); } catch {}
  });
}

// Load the task renderer only when the team opens its board.
function showTasks() {
  const panel = document.querySelector('[data-tab-panel="tasks"]');
  taskModule ??= import('./studio-tasks.js?v=1').then(({setupTaskList}) =>
    setupTaskList(panel, () => currentStage + 1, stages)
  ).catch(() => {
    taskModule = null;
    panel.querySelector('.desk-fallback').hidden = false;
    return null;
  });
  taskModule.then(restore => { if (currentTab === 'tasks') restore?.(); });
}
for (const link of document.querySelectorAll('[data-stage-tasks]')) {
  link.addEventListener('click', event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    history.pushState(null, '', link.href);
    restoreView();
    document.querySelector('[data-tab=tasks]').focus();
  });
}

function updateStageScopes(index) {
  const create = document.querySelector('[data-create-task]');
  if (create) {
    const url = new URL(create.href);
    url.searchParams.set('view_stage', index + 1);
    create.href = url.pathname + url.search + url.hash;
  }
  document.querySelectorAll('[data-stage-scope]').forEach(select => {
    const panel = select.closest('[data-tab-panel]');
    select.querySelector('[value=stage]').textContent = 'Этап ' + (index + 1) + ' · ' + stages[index].name;
    if (panel.dataset.tabPanel === 'tasks') {
      if (currentTab === 'tasks') panel.dispatchEvent(new Event('scope-change'));
      return;
    }
    const entries = [...panel.querySelectorAll('[data-entry-stage]')];
    entries.forEach(entry => {
      entry.hidden = select.value === 'stage' && Number(entry.dataset.entryStage) !== index + 1;
    });
    panel.querySelector('[data-scope-empty]').hidden = entries.some(entry => !entry.hidden);
  });
}

document.querySelectorAll('[data-stage-scope]').forEach(select => {
  const label = select.closest('label');
  if (label) label.hidden = false;
  if (!select.closest('[data-task-studio]')) select.addEventListener('change', () => updateStageScopes(currentStage));
});

for (const field of document.querySelectorAll('[data-stage-draft] textarea[name=result]')) {
  const count = document.createElement('span');
  count.className = 'desk-count';
  count.setAttribute('aria-hidden', 'true');
  field.closest('label').append(count);
  const update = () => {
    const words = field.value.trim().match(/\S+/g)?.length || 0;
    count.textContent = (words ? 'Слов ' + words + ' · ' : '') + field.value.length + ' / ' + field.maxLength;
    count.classList.toggle('near-limit', field.value.length >= field.maxLength * 0.9);
  };
  field.addEventListener('input', update);
  window.addEventListener('pageshow', update);
  update();
}
