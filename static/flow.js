// One illustration per cover, repainted only on resize or a change of theme.
function drawLandscape(canvas, width, height) {
  const ctx = canvas.getContext('2d');
  if (!ctx || !width || !height) return;
  const dark = document.documentElement.dataset.theme === 'dark';
  const scale = 2;
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  ctx.scale(scale, scale);
  const x = value => width * value / 800;
  const y = value => height * value / 300;
  const unit = Math.min(width / 700, height / 270);
  let seed = 41;
  function random() {
    seed = seed * 16807 % 2147483647;
    return seed / 2147483647;
  }
  function dot(cx, cy, radius, fill) {
    ctx.fillStyle = fill;
    ctx.beginPath();
    ctx.arc(cx, cy, radius, 0, Math.PI * 2);
    ctx.fill();
  }
  const sky = ctx.createLinearGradient(0, 0, 0, height);
  sky.addColorStop(0, dark ? '#192426' : '#f2f1e9');
  sky.addColorStop(.68, dark ? '#53605b' : '#e5dcc6');
  sky.addColorStop(1, dark ? '#273637' : '#e9e9dc');
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, width, height);
  if (dark) {
    for (let i = 0; i < 95; i++) {
      dot(random() * width, random() * height * .48, .25 + random() * .65, '#fffce48c');
    }
  }
  dot(x(458), y(87), 44 * unit, dark ? '#ffe4b6' : '#e59862');
  if (!dark) {
    ctx.strokeStyle = '#3e554f';
    ctx.lineWidth = Math.max(.85, 1.4 * unit);
    for (const [px, py, size] of [[343,58,8],[366,45,6],[378,66,4]]) {
      ctx.beginPath();
      ctx.moveTo(x(px-size),y(py-4));
      ctx.quadraticCurveTo(x(px-3),y(py-4),x(px),y(py));
      ctx.quadraticCurveTo(x(px+1),y(py-5),x(px+size),y(py-6));
      ctx.stroke();
    }
  }
  for (let i = 0; i < 26; i++) {
    ctx.fillStyle = dark ? '#bfc6b31a' : '#fffaf144';
    ctx.fillRect(x(280 + random() * 335), y(92 + random() * 55), x(22 + random() * 107), .4 + random());
  }
  // Midpoint displacement keeps the silhouette crisp at any screen density.
  function ridge(points, roughness) {
    const path = new Path2D();
    path.moveTo(0, height);
    function edge(ax, ay, bx, by) {
      if (bx - ax < 1.4) {
        path.lineTo(bx, by);
        return;
      }
      const mx = (ax + bx) / 2;
      const my = (ay + by) / 2 + (random() - .5) * roughness * Math.pow(bx - ax, .74);
      edge(ax, ay, mx, my);
      edge(mx, my, bx, by);
    }
    let previous = [0, y(points[0][1])];
    path.lineTo(...previous);
    for (const [px, py] of points.slice(1)) {
      edge(...previous, x(px), y(py));
      previous = [x(px), y(py)];
    }
    path.lineTo(width, height);
    path.closePath();
    return path;
  }
  function mountain(points, color, roughness) {
    const path = ridge(points, roughness);
    ctx.fillStyle = color;
    ctx.fill(path);
    return path;
  }
  mountain([[0,172],[162,108],[225,134],[287,71],[304,90],[324,74],[359,102],[389,91],[480,156],
    [580,78],[683,130],[754,74],[800,101]], dark ? '#667370' : '#b5c3ba', .76);
  mountain([[0,156],[170,181],[236,121],[309,155],[390,106],[447,144],[529,87],
    [566,116],[641,71],[690,121],[800,92]], dark ? '#415451' : '#8ea39b', 1.1);

  const peak = ridge([[0,228],[185,193],[276,171],[318,185],[387,136],[426,160],
    [491,144],[547,112],[574,118],[646,57],[672,84],[689,81],[748,140],[800,120]], .72);
  ctx.fillStyle = dark ? '#263c40' : '#506c68';
  ctx.fill(peak);
  ctx.save();
  ctx.clip(peak);
  // Broken, sunlit strata on the west faces of the ridges.
  for (const [px, py, reach] of [[646,57,90],[547,112,63],[387,136,68],[689,81,22]]) {
    for (let i = 0; i < 90; i++) {
      const offset = random() * reach;
      const start = px - offset;
      const top = py + offset * .92 - 6;
      const length = (1 - offset / reach) * (26 + random() * 79);
      ctx.beginPath();
      ctx.moveTo(x(start), y(top));
      ctx.lineTo(x(start - length * .22), y(top + length * .42));
      ctx.lineTo(x(start - length * .10), y(top + length * .36));
      ctx.lineTo(x(start - length * .52), y(top + length));
      ctx.lineTo(x(start + 1 + random() * 4), y(top));
      ctx.fillStyle = dark ? 'rgba(190,205,192,.085)' : 'rgba(243,239,216,.11)';
      ctx.fill();
    }
  }
  ctx.restore();
  function forest(points, color, size) {
    mountain(points, color, .28);
    ctx.fillStyle = color;
    for (let i = 1; i < points.length; i++) {
      const [left, start] = points[i - 1];
      const [right, end] = points[i];
      for (let px = left; px < right; px += 2 + random() * size * .18) {
        const base = y(start + (end - start) * (px - left) / (right - left) + 6);
        const h = (9 + size * random() ** 2) * unit;
        ctx.beginPath();
        for (let level = 0; level < 7; level++) {
          const tip = base - h + level * h * .115;
          const radius = h * (.048 + level * .021);
          ctx.moveTo(x(px), tip);
          ctx.lineTo(x(px) - radius, tip + h * .30);
          ctx.lineTo(x(px), tip + h * .25);
          ctx.lineTo(x(px) + radius, tip + h * .32);
        }
        ctx.fill();
      }
    }
  }
  forest([[0,250],[115,194],[262,225],[373,193],[455,212],[589,172],[716,190],[800,139]],
    dark ? '#192f31' : '#344f4c', 19);
  forest([[0,238],[117,223],[217,262],[351,234],[433,257],[559,232],[686,224],[800,171]],
    dark ? '#102023' : '#243c39', 35);
  forest([[0,262],[145,247],[304,296],[475,278],[615,287],[747,230],[800,215]],
    dark ? '#0a1519' : '#142b2b', 60);

  if (!canvas.hasAttribute('data-accepted')) return;
  const completed = Number(canvas.dataset.accepted);
  const stops = [[289,238],[369,202],[460,213],[549,148],[646,60]];
  const radius = Math.max(2.5, 5 * unit);
  const paper = '#fff6db';
  ctx.lineWidth = Math.max(1.2, 1.7 * unit);
  ctx.lineCap = 'round';
  for (let i = 1; i < stops.length; i++) {
    const [ax, ay] = stops[i - 1];
    const [bx, by] = stops[i];
    ctx.beginPath();
    ctx.moveTo(x(ax), y(ay));
    ctx.bezierCurveTo(x(ax + 36), y(ay - 25), x(bx - 26), y(by + 27), x(bx), y(by));
    ctx.setLineDash(i <= completed ? [] : [2, 5]);
    ctx.strokeStyle = paper;
    ctx.stroke();
  }
  ctx.setLineDash([]);
  for (const [i, [px, py]] of stops.entries()) {
    const cx = x(px), cy = y(py);
    if (i === 4) {
      ctx.fillStyle = paper;
      ctx.fillRect(cx - .75, cy - radius * 7, 1.5, radius * 7);
      ctx.fillStyle = '#ff9257';
      ctx.beginPath();
      ctx.moveTo(cx + 1, cy - radius * 7);
      ctx.lineTo(cx + radius * 4.5, cy - radius * 5.6);
      ctx.lineTo(cx + 1, cy - radius * 4.2);
      ctx.fill();
    }
    const current = i === completed;
    if (current) {
      dot(cx, cy, radius * 2.8, '#ffad6255');
      dot(cx, cy, radius * 1.85, paper);
    }
    dot(cx, cy, radius * (current ? 1.36 : 1), current ? '#ec7736' : paper);
    if (i > completed) dot(cx, cy, radius * .62, '#233637');
  }
}

for (const canvas of document.querySelectorAll('canvas.flow-art')) {
  const paint = () => drawLandscape(canvas, canvas.clientWidth, canvas.clientHeight);
  new ResizeObserver(paint).observe(canvas);
  new MutationObserver(paint).observe(document.documentElement, {attributes:true, attributeFilter:['data-theme']});
}
