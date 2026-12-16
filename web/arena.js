// Облегчённая интерактивная арена. Отрисовка не обращается к обучающему движку.
const directions = [[-1, 0], [0, -1], [0, 1], [1, 0]];
const keys = ['ArrowLeft', 'ArrowUp', 'ArrowDown', 'ArrowRight', 'KeyA', 'KeyW', 'KeyS', 'KeyD'];
const sprites = [1, 2, 3, 4].map(n => {
  const img = new Image();
  img.src = 'media/tank_' + n + '.png';
  return img;
});
const walls = [[54, 240, 32, 128], [200, 120, 32, 300], [540, 24, 32, 128],
  [540, 240, 54, 128], [600, 300, 128, 128], [976, 240, 32, 128], [540, 500, 320, 128]];
const intersects = (a, b) => a[0] < b[0] + b[2] && a[0] + a[2] > b[0] &&
  a[1] < b[1] + b[3] && a[1] + a[3] > b[1];

function distance(x, y, dx, dy, rect) {
  let near = 0, far = Infinity;
  for (const [p, delta, min, size] of [[x, dx, rect[0], rect[2]], [y, dy, rect[1], rect[3]]]) {
    if (Math.abs(delta) < 1e-8) {
      if (p < min || p > min + size) return Infinity;
    } else {
      const t1 = (min - p) / delta, t2 = (min + size - p) / delta;
      near = Math.max(near, Math.min(t1, t2));
      far = Math.min(far, Math.max(t1, t2));
    }
  }
  return near <= far ? near : Infinity;
}

export function arena(root) {
  root.innerHTML = '<canvas width="1200" height="800" tabindex="0" aria-label="Интерактивная арена. Управляйте стрелками или WASD."></canvas>' +
    '<div class="controls"><span class="score" aria-live="polite"></span><div class="pad"></div>' +
    '<label><input type="checkbox" checked>Лидар</label><button class="reset" type="button" aria-label="Сбросить арену"><svg><use href="#reset"/></svg></button></div>' +
    '<div class="legend"><span>Цель</span><span>Стена</span>Стрелки или WASD</div>';
  if (root.id === 'player') {
    const note = document.createElement('p');
    note.className = 'movie-caption';
    note.textContent = 'Пробная арена · фиксированная карта · 16 лучей лидара';
    root.append(note);
  }
  const canvas = root.querySelector('canvas'), ctx = canvas.getContext('2d');
  const lidar = root.querySelector('input'), counter = root.querySelector('.score');
  const w = canvas.width, h = canvas.height;
  let tank, targets, score, facing, timer, config, randomSeed;
  const random = () => {
    randomSeed = (Math.imul(randomSeed, 1664525) + 1013904223) >>> 0;
    return randomSeed / 4294967296;
  };
  function addTarget() {
    for (let n = 0; n < 300; n++) {
      const box = [Math.floor(random() * (w - 64)), Math.floor(random() * (h - 64)), 64, 64];
      if (!intersects(box, tank) && !walls.some(r => intersects(r, box)) && !targets.some(r => intersects(r, box))) {
        targets.push(box);
        return;
      }
    }
  }
  function draw() {
    ctx.fillStyle = '#ffb64e'; ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = '#f92513'; walls.forEach(r => ctx.fillRect(...r));
    ctx.fillStyle = '#008b12'; targets.forEach(r => ctx.fillRect(...r));
    const x = tank[0] + 48, y = tank[1] + 48;
    if (lidar.checked) {
      ctx.lineWidth = 3; ctx.strokeStyle = '#24ff65'; ctx.beginPath();
      const depth = Math.max(1, Math.min(32, config.LidarLevel || 4));
      const range = config.LidarDistance || 540;
      const angles = new Set();
      for (let i = -depth; i <= depth; i++) {
        const a = i * (config.LidarAngle || 90) / depth + (config.LidarRotate ? facing : 0);
        angles.add((a + 720) % 360);
        if (config.LidarMirrored !== false) angles.add((a + 900) % 360);
      }
      for (const angle of angles) {
        const dx = Math.sin(angle * Math.PI / 180), dy = -Math.cos(angle * Math.PI / 180);
        let length = range;
        for (const obstacle of walls) length = Math.min(length, distance(x, y, dx, dy, obstacle));
        for (const target of targets) length = Math.min(length, distance(x, y, dx, dy, target));
        ctx.moveTo(x, y); ctx.lineTo(x + dx * length, y + dy * length);
      }
      ctx.stroke();
    }
    const sprite = sprites[(config.TankSprite || 2) - 1];
    if (sprite?.naturalWidth) {
      ctx.save(); ctx.translate(x, y); ctx.rotate(facing * Math.PI / 180); ctx.imageSmoothingEnabled = false;
      ctx.drawImage(sprite, -48, -48, 96, 96); ctx.restore();
    }
    counter.textContent = 'Собрано ' + score;
  }
  function stop() { clearInterval(timer); timer = null; }
  function reset(settings = config) {
    stop(); config = settings; randomSeed = config.Seed || 10004;
    score = 0; facing = 0; tank = [323, 380, 96, 96]; targets = [];
    for (let i = 0; i < Math.min(32, config.TargetCount || 9); i++) addTarget();
    lidar.checked = config.Sensor == null || config.Sensor === 2;
    draw();
  }
  function move(i) {
    if (!root.offsetWidth) return stop();
    facing = [-90, 0, 180, 90][i];
    const [dx, dy] = directions[i], speed = Math.max(1, Math.min(96, config.MoveSpeed || 12));
    const next = [tank[0] + dx * speed, tank[1] + dy * speed, 96, 96];
    if (next[0] >= 0 && next[1] >= 0 && next[0] <= w - 96 && next[1] <= h - 96 && !walls.some(r => intersects(next, r))) {
      tank = next;
      for (let j = targets.length - 1; j >= 0; j--) {
        if (intersects(tank, targets[j])) { targets.splice(j, 1); score++; addTarget(); }
      }
    }
    draw();
  }
  function hold(i) { stop(); move(i); timer = setInterval(() => move(i), 63); }
  for (const [i, title] of ['Влево', 'Вверх', 'Вниз', 'Вправо'].entries()) {
    const button = document.createElement('button');
    button.type = 'button'; button.textContent = '←↑↓→'[i]; button.setAttribute('aria-label', title);
    button.onpointerdown = e => {
      if (e.button !== 0) return;
      button.setPointerCapture(e.pointerId); hold(i);
    };
    button.onpointerup = button.onpointercancel = button.onlostpointercapture = stop;
    button.onclick = e => { if (!e.detail) move(i); };
    root.querySelector('.pad').append(button);
  }
  root.onkeydown = e => {
    const i = keys.indexOf(e.code);
    if (i < 0 || e.altKey || e.ctrlKey || e.metaKey) return;
    e.preventDefault();
    if (!e.repeat) hold(i % 4);
  };
  root.onkeyup = e => { if (keys.includes(e.code)) stop(); };
  root.onfocusout = stop;
  window.addEventListener('blur', stop);
  document.addEventListener('visibilitychange', stop);
  root.querySelector('.reset').onclick = () => reset();
  lidar.onchange = draw;
  for (const img of sprites) img.addEventListener('load', draw);
  reset({});
  return { reset, stop, focus: () => canvas.focus({preventScroll:true}) };
}
