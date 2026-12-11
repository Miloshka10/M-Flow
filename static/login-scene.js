/* The sign-in form and the still illustration also work without this enhancement. */
(() => {
  const scene = document.querySelector('#account-entry .cableway');
  const button = document.querySelector('#account-entry .scene-toggle');
  if (!scene || !button || !scene.animate) return;

  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const compact = matchMedia('(max-height: 480px)');
  const pauseKey = 'mflow-login-paused';
  let paused = false;
  try { paused = sessionStorage.getItem(pauseKey) === '1'; } catch { /* Private browsing. */ }

  const animations = [];
  function loop(element, frames, duration, phase = 0, direction = 'normal') {
    animations.push(element.animate(frames, {
      duration, delay: -phase * duration, iterations: Infinity, direction,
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
    button.hidden = disabled;
    button.classList.toggle('paused', paused);
    button.title = paused ? 'Продолжить анимацию' : 'Приостановить анимацию';
    button.setAttribute('aria-label', button.title);
    if (disabled) {
      animations.splice(0).forEach(animation => animation.cancel());
      return;
    }
    const play = !paused && !document.hidden;
    if (play && !animations.length) startScene();
    animations.forEach(animation => play ? animation.play() : animation.pause());
  }

  button.addEventListener('click', () => {
    paused = !paused;
    try { sessionStorage.setItem(pauseKey, paused ? '1' : '0'); } catch { /* Keep in memory. */ }
    sync();
  });
  document.addEventListener('visibilitychange', sync);
  reduced.addEventListener('change', sync);
  compact.addEventListener('change', sync);
  new MutationObserver(sync).observe(document.documentElement, {
    attributes: true, attributeFilter: ['data-animations']
  });
  sync();
})();
