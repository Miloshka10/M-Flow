// Input travel is linear. The flywheel follows the requested speed exponentially,
// with finite driving torque during acceleration. Time is measured in seconds.
export function advance(motor, state, gas, brake, dt, time) {
  const pedal = (value, held) => held ? Math.min(1, value + dt / .4) : Math.max(0, value - dt / .25);
  motor.throttle = pedal(motor.throttle, gas);
  motor.brake = pedal(motor.brake, brake);
  const idle = 900 + 19 * Math.sin(time * 2.7) + 11 * Math.sin(time * 5.1);
  const running = state === 'running' || state === 'idle';
  let target = running ? idle + motor.throttle * (5800 - idle) : 0;
  if (running && motor.rpm > 5570 && time >= (motor.cutUntil || 0)) motor.cutUntil = time + .105;
  motor.cut = running && time < (motor.cutUntil || 0);
  if (motor.cut) target = 5020;
  target *= 1 - .46 * motor.brake;
  if (state === 'starter') target = 260;
  if (state === 'catch') target = 1400;
  const tau = motor.cut ? .45 : state === 'stall' ? .105 : state === 'starter' ? .075 : state === 'catch' ? .10
    : target > motor.rpm ? .7 : 1.5 / (1 + 3 * motor.brake);
  const previous = motor.rpm;
  const change = (target - previous) * -Math.expm1(-dt / tau);
  motor.rpm += running ? Math.min(change, 2100 * dt) : change;
  if (!target && motor.rpm < 1) motor.rpm = 0;
  motor.angle = (motor.angle + (previous + motor.rpm) * Math.PI / 60 * dt) % (4 * Math.PI);
}
