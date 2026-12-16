import { arena } from './arena.js';
import { builder, el, sensors, settingsPanel } from './builder.js';

const $ = selector => document.querySelector(selector);
const format = new Intl.NumberFormat('ru-RU', {maximumFractionDigits:4});
const num = v => !Number.isFinite(v) ? '—' :
  (v !== 0 && Math.abs(v) < 0.0001 ? v.toExponential(2).replace('.', ',') : format.format(v));
const percent = v => Number.isFinite(v) ? num(Math.round(v * 1000) / 10) + ' %' : '—';
const date = v => new Date(v).toLocaleDateString('ru-RU', {day:'numeric', month:'long', year:'numeric', timeZone:'Europe/Moscow'});
const statusNames = {completed:'Завершён', stopped:'Остановлен', interrupted:'Прерван', failed:'Ошибка', running:'В работе', paused:'На паузе'};
const home = arena($('#player')), useExperiment = builder();
let index, runs, experiments, selected, plotObserver, request;
let listReady = false;

const video = $('#arena-video'), seek = $('#seek'), play = $('#toggle-video');
function time(s) { return Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0'); }
function position() {
  if (Number.isFinite(video.duration)) {
    seek.max = video.duration;
    $('#duration').textContent = time(video.duration);
  }
  seek.value = video.currentTime;
  $('#elapsed').textContent = time(video.currentTime);
}
function showState() {
  play.querySelector('use').setAttribute('href', video.paused ? '#play' : '#pause');
  play.setAttribute('aria-label', video.paused ? 'Воспроизвести запись' : 'Приостановить запись');
}
play.onclick = video.onclick = async () => {
  if (!video.paused) { video.pause(); return; }
  try { await video.play(); } catch { video.controls = true; }
};
video.onloadedmetadata = video.ontimeupdate = position;
video.onplay = video.onpause = video.onended = showState;
seek.oninput = () => { if (Number.isFinite(video.duration)) video.currentTime = Number(seek.value); };
position();
$('#fullscreen').onclick = async () => {
  if (document.fullscreenElement) return document.exitFullscreen();
  if ($('#movie').requestFullscreen) await $('#movie').requestFullscreen().catch(() => video.webkitEnterFullscreen?.());
  else video.webkitEnterFullscreen?.();
};
function manualMode(manual) {
  $('#watch').setAttribute('aria-pressed', !manual); $('#manual').setAttribute('aria-pressed', manual);
  $('#movie').hidden = manual; $('#player').hidden = !manual;
  if (manual) { video.pause(); home.focus(); } else home.stop();
}
$('#manual').onclick = () => manualMode(true);
$('#watch').onclick = () => manualMode(false);

function values(items) {
  const list = el('dl', null, 'values');
  for (const [label, value] of items) {
    const cell = el('div'); cell.append(el('dt', label), el('dd', value)); list.append(cell);
  }
  return list;
}
function renderSummary() {
  const summary = index.summary, strip = $('#totals');
  strip.replaceChildren();
  for (const [value, label, route] of [
    [summary.experiments, 'экспериментов'], [summary.runs, 'запусков'],
    [summary.evalEpisodes, 'эпизода оценки'], [index.rounds.length, 'раундов сравнения', 'rounds/' + index.rounds[0].id]
  ]) {
    const link = el('a'); link.href = '#' + (route || 'experiments');
    link.append(el('strong', num(value)), el('span', label)); strip.append(link);
  }
  $('#as-of').textContent = 'Данные на ' + date(index.asOf);
  $('#snapshot-date').textContent = 'Срез на ' + date(index.asOf);
  const selector = $('#choose-round');
  selector.replaceChildren(...index.rounds.map(r => new Option(r.id, r.id)));
  selector.onchange = () => { location.hash = 'rounds/' + selector.value; };
}
function renderRound(id) {
  const r = index.rounds.find(item => item.id === id) || index.rounds[0];
  $('#choose-round').value = r.id;
  const panel = el('div', null, 'round-body'), left = el('div'), right = el('div');
  left.append(el('h3', r.title), el('p', r.description),
    el('p', num(r.stepsPerModel) + ' учебных шагов на модель. Число проверочных заездов в каждой группе — ' + num(r.arms[0].runs) + '.', 'small'),
    el('p', r.conclusion, 'conclusion'));
  const max = Math.max(1,...r.arms.map(a => a.captures));
  for (const [key,label] of [['captures','Всего собрано целей'], ['after128','После шага 128'], ['lateCaptures','За последние 5 000 шагов']]) {
    const group = el('div', null, 'bar-group');
    group.append(el('h4', label));
    for (const arm of r.arms) {
      const row = el('div',null,'bar-item'), track = el('div',null,'track'), fill = el('i');
      fill.style.width = 100 * arm[key] / max + '%';
      track.append(fill); row.append(el('span',arm.name), track, el('strong',num(arm[key]))); group.append(row);
    }
    right.append(group);
  }
  panel.append(left, right); $('#round-result').replaceChildren(panel);
}
for (const [i, name] of sensors.entries()) $('#sensor-filter').add(new Option(name, i));
function filterList() {
  if (!index) return;
  const search = $('#query').value.toLowerCase().trim(), sensor = $('#sensor-filter').value, status = $('#status-filter').value;
  const fragment = document.createDocumentFragment();
  let count = 0;
  for (const e of index.experiments) {
    if (sensor && e.settings.Sensor !== Number(sensor)) continue;
    const profileMatch = (e.name + ' ' + e.settings.Seed).toLowerCase().includes(search);
    const matches = e.runIds.map(id => runs.get(id)).filter(r => (!status || r.status === status) &&
      (profileMatch || (r.id + ' ' + r.seed).toLowerCase().includes(search)));
    if (!matches.length && (e.runIds.length || !profileMatch || (status && status !== 'empty'))) continue;
    const run = matches[0], row = el('a');
    row.href = '#experiments/' + e.id + (run ? '/' + run.id : '');
    if (e.id === selected) row.setAttribute('aria-current', 'true');
    const subtitle = run ? run.id + ' · ' + statusNames[run.status] + ' · ' + num(run.steps) + ' шаг.' : 'Без запусков';
    row.append(el('strong', e.name), el('span',subtitle));
    fragment.append(row); count++;
  }
  if (!count) fragment.append(el('p','Совпадений нет. Измените запрос или сбросьте фильтры.','empty'));
  $('#matches').textContent = 'Найдено ' + count + ' из ' + index.experiments.length;
  $('#results').replaceChildren(fragment); listReady = true;
}
$('#query').oninput = $('#sensor-filter').onchange = $('#status-filter').onchange = filterList;
$('#clear-filters').onclick = () => {
  $('#query').value = $('#sensor-filter').value = $('#status-filter').value = ''; filterList();
};

const chartOptions = [
  ['eval','meanScore','Оценка · цели за эпизод'], ['eval','meanReturn','Оценка · награда'],
  ['eval','successRate','Оценка · доля успехов'], ['train','meanScore','Обучение · цели за эпизод'],
  ['train','meanReturn','Обучение · награда'], ['train','successRate','Обучение · доля успехов'],
  ['metrics','loss','Функция потерь'], ['metrics','tdError','Ошибка TD'], ['metrics','epsilon','Значение ε'],
  ['metrics','replay','Размер буфера'], ['metrics','updates','Обновления сети'], ['metrics','stepsPerSecond','Шагов в секунду']
];
function svg(tag, attributes = {}, text) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key,value] of Object.entries(attributes)) node.setAttribute(key, value);
  if (text != null) node.textContent = text;
  return node;
}
function drawPlot(box, detail) {
  const options = chartOptions.filter(([series]) => detail[series].length);
  if (!options.length) { box.textContent = 'Для этого запуска нет точек графика.'; return; }
  const header = el('div',null,'toolbar'), select = el('select');
  select.setAttribute('aria-label','Показатель графика');
  options.forEach(([, ,name], i) => select.add(new Option(name,i)));
  header.append(el('h3','Динамика'), select);
  const plot = svg('svg',{role:'img'}), range = el('input'), point = el('div',null,'point');
  range.type = 'range'; range.min = 0; range.step = 1; range.setAttribute('aria-label','Точка графика');
  box.replaceChildren(header, plot, range, point, el('p','По горизонтали — шаг обучения. В длинных сериях показана выборка с крайними точками и локальными экстремумами.', 'small'));
  function draw(reset = false) {
    const [series,key,label] = options[select.selectedIndex], data = detail[series];
    const formatY = key === 'successRate' ? percent : num;
    const w = Math.max(200, Math.round(plot.getBoundingClientRect().width)), h = Math.round(plot.getBoundingClientRect().height) || 230;
    const xs = data.map(p => p.step), ys = data.map(p => p[key]);
    const minX = xs[0], maxX = xs[xs.length-1], minY = Math.min(0,...ys), maxY = Math.max(0,...ys);
    const top = 14, bottom = h - 29, right = w - 6, left = Math.min(87, Math.max(39, 10 + Math.max(formatY(minY).length,formatY(maxY).length) * 7.8));
    const x = step => maxX === minX ? (left+right)/2 : left + (step-minX)/(maxX-minX) * (right-left);
    const y = value => bottom - (value-minY)/(maxY-minY || 1) * (bottom-top);
    plot.setAttribute('viewBox','0 0 '+w+' '+h); plot.setAttribute('aria-label',label+' по шагам');
    plot.replaceChildren();
    for (let i=0;i<=4;i++) {
      const value = minY + (maxY-minY || 1) * i/4, py = y(value);
      plot.append(svg('line',{x1:left,x2:right,y1:py,y2:py,stroke:'#d9ddd9'}),
        svg('text',{x:left-8,y:py+4,'text-anchor':'end'},formatY(value)));
    }
    plot.append(svg('text',{x:left,y:h-6},num(minX)));
    if (minX !== maxX) plot.append(svg('text',{x:right,y:h-6,'text-anchor':'end'},num(maxX)));
    const path = data.map((p,i) => (i?'L':'M') + x(p.step).toFixed(2) + ' ' + y(p[key]).toFixed(2)).join('');
    const marker = svg('circle',{r:5,fill:'#006e62',stroke:'white','stroke-width':2});
    const guide = svg('line',{y1:top,y2:bottom,stroke:'#ad4f08','stroke-dasharray':'4 3'});
    plot.append(svg('path',{d:path,stroke:'#006e62','stroke-width':2,fill:'none'}),guide,marker);
    range.max = data.length - 1; range.disabled = data.length === 1;
    if (reset) range.value = range.max;
    function inspect() {
      const p = data[Number(range.value)], px = x(p.step);
      marker.setAttribute('cx',px); marker.setAttribute('cy',y(p[key]));
      guide.setAttribute('x1',px); guide.setAttribute('x2',px);
      point.replaceChildren(el('span','Шаг ' + num(p.step)),el('span',formatY(p[key]) + (p.episodes ? ' · эпизодов ' + num(p.episodes) : '')));
      range.setAttribute('aria-valuetext',Array.from(point.children, span => span.textContent).join(' · '));
    }
    range.oninput = inspect; inspect();
    plot.onpointermove = plot.onclick = e => {
      const px = e.clientX - plot.getBoundingClientRect().left;
      let nearest = 0;
      for (let i=1;i<xs.length;i++) if (Math.abs(x(xs[i])-px) < Math.abs(x(xs[nearest])-px)) nearest = i;
      range.value = nearest; inspect();
    };
  }
  select.onchange = () => draw(true); draw(true);
  plotObserver = new ResizeObserver(() => draw()); plotObserver.observe(box);
}

function phase(container, title, data) {
  const section = el('section',null,'metric-summary');
  section.append(el('h3',title));
  if (data) section.append(values([['Эпизодов',num(data.episodes)],['Целей за эпизод',num(data.meanScore)],['Сумма наград¹',num(data.meanReturn)],['С успехом',percent(data.successRate)]]));
  else section.append(el('p','Нет записанных эпизодов.','muted'));
  container.append(section);
}
async function loadDetails(run, body) {
  request = new AbortController();
  const box = el('div','Загружаем измерения…','plot');
  body.append(box);
  try {
    if (!/^R[0-9]+$/.test(run.id) || run.detail !== 'data/runs/' + run.id + '.json') throw new Error();
    const response = await fetch(run.detail,{signal:request.signal});
    if (!response.ok) throw new Error();
    const detail = await response.json();
    if (detail.id !== run.id || !['train','eval','metrics'].every(key => Array.isArray(detail[key]) &&
        detail[key].length <= 1000 && detail[key].every(p => Number.isFinite(p.step) && chartOptions.every(([phase,k]) => phase !== key || Number.isFinite(p[k]))))) throw new Error();
    if (!box.isConnected) return;
    drawPlot(box,detail);
    if (detail.windows) {
      const panel = el('div',null,'metric-summary');
      panel.append(el('h3','Первые и последние 100 серий оценки'));
      for (const time of [detail.windows.early,detail.windows.late]) {
        panel.append(el('p','Шаги ' + num(time.fromStep) + ' — ' + num(time.toStep),'muted'),
          values([['Эпизодов',num(time.episodes)],['Целей за эпизод',num(time.meanScore)],['С успехом',percent(time.successRate)]]));
      }
      box.after(panel);
    }
  } catch (e) {
    if (e.name === 'AbortError' || !box.isConnected) return;
    const retry = el('button','Повторить загрузку графика','minor');
    retry.onclick = () => { box.remove(); loadDetails(run,body); };
    box.replaceChildren(el('p','Не удалось получить измерения.'),retry);
  }
}
function renderExperiment(id, runId) {
  const e = experiments.get(id) || index.experiments[0], target = $('#experiment');
  selected = e.id;
  if (!listReady) filterList();
  for (const link of document.querySelectorAll('#results a')) {
    if (link.hash.split('/')[1] === selected) link.setAttribute('aria-current','true');
    else link.removeAttribute('aria-current');
  }
  const h = el('div',null,'row'), clone = el('button','Открыть в конструкторе →','text-link');
  clone.onclick = () => useExperiment(e);
  h.append(el('h2',e.name),clone);
  target.replaceChildren(h,el('p','Создан ' + date(e.createdAt) + ' · ' + e.settings.HiddenLayers.join(' × ') + ' · seed ' + e.settings.Seed,'muted'));
  const r = runs.get(e.runIds.includes(runId) ? runId : e.runIds[0]);
  if (r) {
    const toolbar = el('div',null,'toolbar'), select = el('select');
    select.setAttribute('aria-label','Запуск эксперимента');
    for (const key of e.runIds) {
      const item = runs.get(key);
      select.add(new Option(key + ' · seed ' + item.seed, key));
    }
    select.value = r.id;
    select.onchange = () => { location.hash = 'experiments/' + e.id + '/' + select.value; };
    const status = el('span',statusNames[r.status], 'status'); status.dataset.status = r.status;
    toolbar.append(select,status);
    target.append(toolbar,el('p','Старт ' + date(r.startedAt) + (r.endedAt ? ' · окончание ' + date(r.endedAt) : '') + ' (мск)', 'muted'),
      values([['Выполнено шагов',num(r.steps)],['Лимит шагов',num(r.budget)],['Сохранений',num(r.checkpoints)],['Устройство',r.device || 'Не записано']]));
    if (r.parentId && runs.has(r.parentId)) {
      const parent = el('a','Исходный запуск ' + r.parentId,'minor');
      parent.href = '#experiments/' + runs.get(r.parentId).experimentId + '/' + r.parentId; target.append(parent);
    }
    phase(target,'Оценка',r.eval); phase(target,'Обучение',r.train);
    if (r.eval || r.train) target.append(el('p','¹ Средняя сумма наград за эпизод. Успех — хотя бы одна собранная цель.','small'));
    if (r.lastMetrics) target.append(values([['Обновления сети',num(r.lastMetrics.updates)],['Функция потерь',num(r.lastMetrics.loss)],['Шагов в секунду',num(r.lastMetrics.stepsPerSecond)]]));
    loadDetails(r,target);
  } else target.append(el('p','Эксперимент создан без запусков. Можно изучить его настройки или подготовить свою копию.','empty'));
  target.append(el('h3','Настройки эксперимента'),settingsPanel(e.settings));
}
function route() {
  const [name,id,runId] = location.hash.slice(1).split('/');
  const page = ['experiments','constructor'].includes(name) ? name : 'overview';
  request?.abort(); plotObserver?.disconnect();
  for (const link of document.querySelectorAll('nav a')) {
    if (link.hash === '#' + page) link.setAttribute('aria-current','page');
    else link.removeAttribute('aria-current');
  }
  for (const section of ['overview','experiments','constructor']) $('#'+section).hidden = page !== section;
  if (page !== 'overview' || name === 'rounds') { video.pause(); home.stop(); }
  if (page !== 'overview') $('.transfer video').pause();
  document.title = (page === 'experiments' ? 'Эксперименты' : page === 'constructor' ? 'Конструктор' : 'Лаборатория') + ' · tanksAI';
  if (index && page === 'experiments') renderExperiment(id,runId);
  if (index && name === 'rounds') {
    renderRound(id); $('#rounds').scrollIntoView();
  } else if (index && page === 'experiments' && id && matchMedia('(max-width:900px)').matches) {
    $('#experiment').scrollIntoView();
  } else window.scrollTo(0,0);
}
async function load() {
  $('#load-error').hidden = true;
  try {
    const response = await fetch('data/index.json');
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (data.schemaVersion !== 1 || !data.experiments?.length || !data.rounds?.length ||
        !data.experiments.every(e => /^E\d+$/.test(e.id) && Array.isArray(e.runIds) && Array.isArray(e.settings?.HiddenLayers)) ||
        !data.runs.every(r => /^R\d+$/.test(r.id) && Object.hasOwn(statusNames,r.status)) ||
        !data.rounds.every(r => /^\d{3}$/.test(r.id) && r.arms?.length)) throw new Error();
    runs = new Map(data.runs.map(r => [r.id,r]));
    experiments = new Map(data.experiments.map(e => [e.id,e]));
    if (data.experiments.some(e => e.runIds.some(key => runs.get(key)?.experimentId !== e.id))) throw new Error();
    index = data; renderSummary(); renderRound(); route();
  } catch { $('#load-error').hidden = false; }
}
$('#retry').onclick = load;
window.addEventListener('hashchange', route);
route(); load();
