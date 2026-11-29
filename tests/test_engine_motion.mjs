import assert from 'node:assert/strict';
import {advance} from '../static/engine-motion.mjs';

for (const fps of [18, 30, 60, 120]) {
  const dt = 1 / fps;
  const motor = {rpm: 900, angle: 0, throttle: 0, brake: 0};
  let time = 0;
  function step(gas, brake) {
    time += dt;
    advance(motor, 'running', gas, brake, dt, time);
  }
  while (motor.rpm < 4000 && time < 3) step(true, false);
  assert.ok(time >= 1.5 && time <= 2, 'flywheel run-up at ' + fps + ' fps');
  let sawCut = false;
  while (time < 8) {
    step(true, false);
    sawCut ||= motor.cut;
    assert.ok(motor.rpm < 5800);
  }
  assert.ok(sawCut, 'ignition cut at redline');
  for (let i = 0; i < Math.ceil(.26 * fps); i++) step(false, true);
  assert.equal(motor.throttle, 0);
  assert.ok(motor.brake > .6 && motor.brake < 1);
  for (let i = 0; i < 12 * fps; i++) step(false, false);
  assert.ok(Math.abs(motor.rpm - 900) <= 30);
}
console.log('Engine: pedal travel, run-up, limiter and idle at four frame rates passed');
