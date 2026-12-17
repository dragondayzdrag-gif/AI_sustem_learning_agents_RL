import { arena } from './arena.js';
import { builder, el, rayCount, sensors, settingsPanel } from './builder.js';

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
  $('#watch').setAttribute('aria-pressed', !manual); $('#drive').setAttribute('aria-pressed', manual);
  $('#movie').hidden = manual; $('#player').hidden = !manual;
  if (manual) { video.pause(); home.focus(); } else home.stop();
}
$('#drive').onclick = () => manualMode(true);
$('#watch').onclick = () => manualMode(false);
$('#return-video').onclick = () => manualMode(false);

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
    [summary.evalEpisodes, 'эпизода оценки'], [index.manual.summary.experiments, 'ручных конфигураций', 'collection']
  ]) {
    const link = el('a'); link.href = '#' + (route || 'experiments');
    link.append(el('strong', num(value)), el('span', label)); strip.append(link);
  }
  $('#as-of').textContent = 'Данные на ' + date(index.asOf);
  $('#snapshot-date').textContent = 'Срез на ' + date(index.asOf);
}

const metric = $('#compare-metric');
const average = new Intl.NumberFormat('ru-RU', {minimumFractionDigits:3, maximumFractionDigits:3});
function profileLink(row, cls) {
  const link = el('a',null,cls);
  link.href = '#experiments/' + row.experimentId + (row.runId ? '/' + row.runId : '');
  return link;
}
function sensorLabel(settings) {
  return settings.Sensor === 2 ? 'Лидар · ' + rayCount(settings) + ' лучей' : sensors[settings.Sensor];
}
function bar(value, max) {
  const track = el('div',null,'track'), fill = el('i');
  track.setAttribute('aria-hidden','true');
  fill.style.width = 100 * value / max + '%';
  track.append(fill); return track;
}
// Независимая проверка сохранения E130. Агрегаты и единицы сверяются в tools/DqnPlayback/verify.py.
const policies = [
  {label:'Максимум без шума', score:4.35, active:16, area:5.45},
  {label:'Случайный ход', score:38.70, active:410, area:50.60},
  {label:'ε-жадный · ε = 0,05', score:101.65, active:226, area:53.15},
  {label:'NoisyNet · максимум', score:115.65, active:138, area:52.45},
  {label:'Softmax · T = 0,001', score:410.70, active:404, area:74.45},
  {label:'Softmax · T = 0,003', score:423.75, active:757, area:79.90},
  {label:'NoisyNet + Softmax · T = 0,2', score:43.80, active:434, area:53.25},
  {label:'NoisyNet + Softmax · T = 0,001', score:542.75, active:529, area:75.45},
  {label:'NoisyNet + Softmax · T = 0,003', score:474.00, active:858, area:84.50}
];
const policyMetrics = {
  score: {
    unit:'Среднее число собранных целей за заезд',
    reading:'Максимум среднего счёта при T = 0,001. В отдельных заездах с NoisyNet и Softmax результат варьировался от 9 до 1 008 целей.'
  },
  active: {
    unit:'Доля отрезков по 500 ходов хотя бы с одним очком',
    scale:1000,
    reading:'При T = 0,003 сочетание NoisyNet и Softmax принесло очки в 858 отрезках из 1 000. Без шума таких отрезков было 757.'
  },
  area: {
    unit:'Среднее число посещённых участков арены из 96',
    scale:96,
    reading:'Участок 100 × 100 учитываем один раз за заезд, когда в него попадает центр танка. Агент не получает этот показатель на вход.'
  }
};
function renderPolicy(key) {
  const metric = policyMetrics[key], chart = $('#policy-bars');
  const best = Math.max(...policies.map(p => p[key]));
  const decimals = new Intl.NumberFormat('ru-RU',{minimumFractionDigits:2,maximumFractionDigits:2});
  for (const button of document.querySelectorAll('.policy-tabs button')) {
    button.setAttribute('aria-pressed',button.dataset.measure === key);
  }
  $('#policy-unit').textContent = metric.unit;
  $('#policy-reading').textContent = metric.reading;
  chart.replaceChildren();
  for (const policy of policies) {
    const row = el('div',null,'policy-row'), value = policy[key];
    if (value === best) row.classList.add('best');
    row.append(el('span',policy.label),bar(value,metric.scale || best),
      el('strong',key === 'active' ? percent(value / metric.scale) : decimals.format(value)));
    chart.append(row);
  }
}
for (const button of document.querySelectorAll('.policy-tabs button')) {
  button.onclick = () => renderPolicy(button.dataset.measure);
}
renderPolicy('score');

function renderDuel(pair) {
  const results = el('div',null,'duel-results');
  const plural = new Intl.PluralRules('ru-RU');
  for (const row of pair) {
    const s = experiments.get(row.experimentId).settings, totals = row.first400k;
    const unit = {one:'цель',few:'цели',many:'целей'}[plural.select(totals.captures)];
    const link = profileLink(row);
    link.append(el('strong',row.experimentId + ' ↗'), el('span',s.HiddenLayers.join(' × ')),
      el('b',num(totals.captures) + ' ' + unit),
      el('span',average.format(totals.meanScore) + ' за эпизод'),
      el('span','С целью ' + totals.nonzero + '/' + totals.episodes));
    results.append(link);
  }
  const max = Math.max(...pair.flatMap(r => r.first400kBlocks.map(b => b.meanScore)));
  const chart = el('div',null,'segments');
  chart.append(el('h4','Целей за эпизод по отрезкам'));
  for (const [i,block] of pair[0].first400kBlocks.entries()) {
    const group = el('div',null,'period');
    group.append(el('span',(block.toStep / 1000 - 100) + '–' + (block.toStep / 1000) + ' тыс.'));
    for (const row of pair) {
      const value = row.first400kBlocks[i].meanScore;
      group.append(el('span',row.experimentId),bar(value,max),el('strong',num(value)));
    }
    chart.append(group);
  }
  $('#duel').replaceChildren(results,chart);
}
function renderWindows(rows) {
  const max = Math.max(...rows.flatMap(r => [r.early.meanScore,r.late.meanScore]));
  const chart = $('#windows');
  chart.replaceChildren(el('h4','Целей за эпизод'));
  for (const row of rows) {
    const link = profileLink(row,'window-group');
    const title = el('div',null,'row');
    title.append(el('strong',row.experimentId + ' ↗'),el('span',sensorLabel(experiments.get(row.experimentId).settings)));
    link.append(title);
    for (const [label,part] of [['Первые 500',row.early],['Последние 500',row.late]]) {
      const line = el('div',null,'window-bar');
      line.append(el('span',label),bar(part.meanScore,max),el('b',average.format(part.meanScore)));
      link.append(line);
    }
    chart.append(link);
  }
}
function renderProfiles() {
  const {rows} = index.manual, key = metric.value;
  const max = key === 'successRate' ? 1 : Math.max(1,...rows.map(r => r.full?.meanScore || 0));
  const table = $('#profiles'), header = el('div',null,'profile labels');
  const label = metric.selectedOptions[0].text;
  for (const title of ['Опыт','Сенсор и сеть','Шагов','Эпизодов',label,'']) header.append(el('span',title));
  table.replaceChildren(header);
  for (const row of rows) {
    const s = experiments.get(row.experimentId).settings;
    const link = profileLink(row,'profile'), id = el('div'), info = el('div'), result = el('div',null,'profile-score');
    id.append(el('strong',row.experimentId), el('small',row.runId || ''));
    info.append(el('span',sensorLabel(s)),el('small',s.HiddenLayers.join(' × ')));
    const steps = el('span',num(row.steps),'steps'), episodes = el('span',num(row.full?.episodes),'episodes');
    if (row.full) {
      const value = row.full[key];
      result.append(bar(value,max),el('strong',key === 'successRate' ? percent(value) : average.format(value)));
    } else {
      result.textContent = !row.runId ? 'Без запуска' : row.incompleteChecks ? 'Неполная проверка' : 'Без оценки';
    }
    const arrow = el('span','↗');
    arrow.setAttribute('aria-hidden','true');
    link.append(id,info,steps,episodes,result,arrow);
    link.setAttribute('aria-label',[row.experimentId,row.runId,sensorLabel(s),'Слои ' + s.HiddenLayers.join(' на '),
      row.runId && num(row.steps) + ' шагов',row.full && num(row.full.episodes) + ' эпизодов',
      row.full && label,result.textContent,'Открыть в архиве'].filter(Boolean).join(' · '));
    table.append(link);
  }
}
function renderManual() {
  const {rows,summary} = index.manual;
  const pick = (...ids) => ids.map(id => rows.find(r => r.experimentId === id));
  renderDuel(pick('E129','E130'));
  renderWindows(pick('E130','E134','E148'));
  $('#collection-info').textContent = 'Полные проверки есть у ' + summary.withFullChecks + ' из ' + summary.experiments +
    ' конфигураций. В них ' + num(summary.episodes) + ' эпизодов оценки. Длительность обучения, сенсоры и настройки различаются. Откройте строку, чтобы увидеть графики и параметры.';
  $('#collection-note').textContent = 'В сравнение не вошли ' + summary.incompleteChecks + ' неполные проверки (' +
    summary.incompleteEpisodes + ' эпизодов). В архиве сохранены все результаты, в том числе неполные.';
  metric.onchange = renderProfiles;
  renderProfiles();
}
function validManual(data) {
  const {rows,summary,ids} = data.manual;
  const valid = stats => stats && Number.isInteger(stats.checks) && stats.checks > 0 &&
    stats.episodes === stats.checks * 5 && Number.isFinite(stats.meanScore) && stats.meanScore >= 0 &&
    Number.isFinite(stats.successRate) && stats.successRate >= 0 && stats.successRate <= 1;
  return rows.length === 20 && rows.length === ids.length && rows.length === summary.experiments &&
    rows.every((r,i) => r.experimentId === ids[i] && ids[i] === 'E' + (148-i) &&
      experiments.get(ids[i])?.runIds.length === (r.runId ? 1 : 0) &&
      (!r.runId || runs.get(r.runId)?.experimentId === ids[i]) && (r.full == null || valid(r.full)) &&
      (!['E130','E134','E148'].includes(ids[i]) || [r.early,r.late].every(s => valid(s) && s.checks === 100)) &&
      (!['E129','E130'].includes(ids[i]) || (valid(r.first400k) && r.first400k.checks === 40 &&
        r.first400kBlocks.length === 4 && r.first400kBlocks.every(s => valid(s) && s.checks === 10))));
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
    const manual = index.manual.rows.find(row => row.runId === run.id);
    const windows = manual || detail.windows;
    if (windows?.early && windows.late) {
      const panel = el('div',null,'metric-summary');
      panel.append(el('h3',manual ? 'Первые и последние 100 полных проверок' : 'Первые и последние 100 серий оценки'));
      for (const time of [windows.early,windows.late]) {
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
  const anchor = name === 'manual' || name === 'collection';
  if (page !== 'overview' || anchor) { video.pause(); home.stop(); }
  $('.transfer video').pause();
  document.title = (page === 'experiments' ? 'Эксперименты' : page === 'constructor' ? 'Конструктор' : 'Лаборатория') + ' · tanksAI';
  if (index && page === 'experiments') renderExperiment(id,runId);
  if (index && anchor) {
    $('#' + name).scrollIntoView();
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
    if (data.schemaVersion !== 1 || !data.experiments?.length || !data.manual?.rows?.length ||
        !data.experiments.every(e => /^E\d+$/.test(e.id) && Array.isArray(e.runIds) && Array.isArray(e.settings?.HiddenLayers)) ||
        !data.runs.every(r => /^R\d+$/.test(r.id) && Object.hasOwn(statusNames,r.status))) throw new Error();
    runs = new Map(data.runs.map(r => [r.id,r]));
    experiments = new Map(data.experiments.map(e => [e.id,e]));
    if (!validManual(data) || data.experiments.some(e => e.runIds.some(key => runs.get(key)?.experimentId !== e.id))) throw new Error();
    index = data; renderSummary(); renderManual(); route();
  } catch { $('#load-error').hidden = false; }
}
$('#retry').onclick = load;
window.addEventListener('hashchange', route);
route(); load();
