/* Both forms work without the moving landscape. */
(() => {
  const scene = document.querySelector('#account-entry .cableway');
  if (!scene || !scene.animate) return;

  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const compact = matchMedia('(max-height: 480px)');

  const animations = [];
  // Carry only the scene clock across short navigations between account forms.
  const clockKey = 'mflow-entry-scene';
  let elapsed = 0;
  try {
    const saved = JSON.parse(sessionStorage.getItem(clockKey));
    sessionStorage.removeItem(clockKey);
    if (saved && Number.isFinite(saved.time) && Date.now() - saved.at < 5000) {
      elapsed = saved.time;
    }
  } catch { /* Storage is optional. */ }
  window.addEventListener('pagehide', () => {
    if (!animations.length) return;
    const time = elapsed + animations[0].currentTime;
    try { sessionStorage.setItem(clockKey, JSON.stringify({time, at: Date.now()})); } catch {}
  });
  function loop(element, frames, duration, phase = 0, direction = 'normal') {
    animations.push(element.animate(frames, {
      duration, delay: -phase * duration - elapsed, iterations: Infinity, direction,
      easing: direction === 'alternate' ? 'ease-in-out' : 'linear'
    }));
  }

  // Sample the drawn cables just once. Interpolate position and scale together
  // so the cars slow down in the distance and hang vertically on a slope.
  function ride(path, cars, duration, phase, size, reverse = false) {
    const length = path.getTotalLength();
    const frames = Array.from({length: 65}, (_, index) => {
      const t = index / 64;
      const distance = t + .22 * t * (1 - t);
      const point = path.getPointAtLength(distance * length);
      const scale = size * (1.22 - .44 * t);
      return {transform: `translate(${point.x}px, ${point.y}px) scale(${scale})`};
    });
    cars.forEach((car, index) => {
      loop(car, frames, duration, phase + index / cars.length, reverse ? 'reverse' : 'normal');
    });
  }

  function startScene() {
    ride(scene.querySelector('#haul-line'), scene.querySelectorAll('.near-car'), 72000, .316, 1);
    ride(scene.querySelector('#return-line'), scene.querySelectorAll('.distant-car'), 93000, .31, .315, true);

    const clouds = scene.querySelector('.clouds').children;
    loop(clouds[0], [{transform: 'translateX(0)'}, {transform: 'translateX(-96px)'}], 42000, .18, 'alternate');
    loop(clouds[1], [{transform: 'translateX(0)'}, {transform: 'translateX(102px)'}], 55000, .3, 'alternate');
    scene.querySelectorAll('.star').forEach((star, index) => {
      loop(star, [{opacity: .34}, {opacity: .95}], 3200 + index * 710, index, 'alternate');
    });
    scene.querySelectorAll('.chimney-wisp').forEach((wisp, index) => {
      loop(wisp, [
        {opacity: 0, transform: 'translate(0, 3px)'},
        {opacity: .42 - index * .16, offset: .36},
        {opacity: 0, transform: 'translate(9px, -13px)'}
      ], 5500, index ? .8 : .34);
    });
    const birds = scene.querySelector('.day-sky');
    loop(birds, [
      {transform: 'translate(540px, -100px)'},
      {transform: 'translate(0, 0)'},
      {transform: 'translate(-480px, -80px)'}
    ], 65000, .49);
    scene.querySelectorAll('.day-sky path').forEach((bird, index) => {
      loop(bird, [
        {transform: 'scaleY(1)'}, {transform: 'scaleY(.9)', offset: .62}, {transform: 'scaleY(-.35)'}
      ], 1150 + index * 190, index * .43, 'alternate');
    });
    scene.querySelectorAll('.glint').forEach((glint, index) => {
      loop(glint, [
        {opacity: .18, transform: 'translate(-8px, -1px) scaleX(.55)'},
        {opacity: .92, transform: 'translate(9px, 1px) scaleX(1)'}
      ], 2300 + index * 480, index * .57, 'alternate');
    });
  }

  function sync() {
    const disabled = reduced.matches || compact.matches || document.documentElement.dataset.animations === 'off';
    if (disabled) {
      animations.splice(0).forEach(animation => animation.cancel());
      return;
    }
    const play = !document.hidden;
    if (play && !animations.length) startScene();
    animations.forEach(animation => play ? animation.play() : animation.pause());
  }

  document.addEventListener('visibilitychange', sync);
  reduced.addEventListener('change', sync);
  compact.addEventListener('change', sync);
  new MutationObserver(sync).observe(document.documentElement, {
    attributes: true, attributeFilter: ['data-animations']
  });
  sync();
})();
