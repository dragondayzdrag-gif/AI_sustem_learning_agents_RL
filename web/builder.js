import { arena } from './arena.js';

// Экспорт полей SettingAttribute из ExperimentSettings.cs, включая пределы и стандартные значения.
const fields = [
  ["Seed","Эксперимент","Seed",42,1,2147483647,true],
  ["TotalSteps","Эксперимент","Шагов обучения",100000,1,1000000000,true],
  ["EnvironmentCount","Эксперимент","Число сред",4,1,64,true],
  ["CheckpointInterval","Эксперимент","Checkpoint каждые N шагов",25000,100,1000000000,true],
  ["Width","Среда","Ширина",1200,128,8192,false],
  ["Height","Среда","Высота",800,128,8192,false],
  ["UsePythonL1Layout","Среда","Планировка Python L1",true],
  ["RandomizeWalls","Среда","Переставлять стены",false],
  ["WallLayoutSeed","Среда","Seed планировки",1,-2147483648,2147483647,true],
  ["RandomTankSpawn","Среда","Случайный старт танка",false],
  ["TankSprite","Среда","Спрайт танка",2,1,4,true],
  ["TankSize","Среда","Размер танка",96,4,128,false],
  ["MoveSpeed","Среда","Скорость танка",10,1,128,false],
  ["TargetCount","Среда","Целей",1,1,32,true],
  ["TargetSize","Среда","Размер цели",64,4,128,false],
  ["EpisodeSteps","Среда","Шагов в эпизоде",25000,1,1000000,true],
  ["EndOnCapture","Среда","Завершать при захвате",false],
  ["Shooting","Среда","Стрельба",false],
  ["BulletSpeed","Среда","Скорость пули",20,1,1000,false],
  ["BulletSize","Среда","Размер пули",20,1,32,false],
  ["FireCooldown","Среда","Перезарядка, шаги",1,1,1000,true],
  ["Sensor","Сенсоры","Тип входа",2],
  ["LidarLevel","Сенсоры","Уровень лидара",4,1,32,true],
  ["LidarMirrored","Сенсоры","Лидар сзади",true],
  ["LidarRotate","Сенсоры","Вращать лидар",false],
  ["LidarDistance","Сенсоры","Дальность лидара",300,1,12000,false],
  ["LidarOnly","Сенсоры","Только лучи лидара",false],
  ["LidarPosition","Сенсоры","Положение танка при лидаре",false],
  ["LidarAngle","Сенсоры","Полуугол лидара",90,1,90,false],
  ["GridWidth","Сенсоры","Ширина Grid",1200,4,8192,true],
  ["GridHeight","Сенсоры","Высота Grid",800,4,8192,true],
  ["GridCellSize","Сенсоры","Размер клетки Grid",100,4,1024,true],
  ["HiddenLayers","Нейросеть","Скрытые слои",[64,64],4,512,false],
  ["Activation","Нейросеть","Активация",0],
  ["Dueling","Нейросеть","Dueling DQN",true],
  ["DoubleDqn","Нейросеть","Double DQN",true],
  ["Noisy","Нейросеть","NoisyNet",false],
  ["NoiseSigma","Нейросеть","Начальная сигма шума",0.5,0.001,2,false],
  ["Device","Обучение","Устройство обучения",0],
  ["LearningRate","Обучение","Скорость обучения",0.0003,0.000001,0.1,false],
  ["Gamma","Обучение","Дисконтирование (gamma)",0.99,0,1,false],
  ["BatchSize","Обучение","Размер минибатча",64,1,1024,true],
  ["ReplayCapacity","Обучение","Ёмкость replay",50000,64,1000000,true],
  ["WarmupSteps","Обучение","Прогрев, шаги",1000,1,1000000,true],
  ["TrainEvery","Обучение","Обновлять каждые N шагов",4,1,10000,true],
  ["GradientSteps","Обучение","Обновлений за итерацию",1,1,32,true],
  ["NStep","Обучение","Шагов в N-step return",3,1,32,true],
  ["HuberDelta","Обучение","Порог Huber",1,0.01,100,false],
  ["GradientClip","Обучение","Ограничение градиента",10,0.01,1000,false],
  ["TargetUpdateInterval","Обучение","Целевая сеть каждые N обновлений",250,1,100000,true],
  ["TargetTau","Обучение","Коэффициент смешивания target tau",1,0.0001,1,false],
  ["PrioritizedReplay","Обучение","Приоритетный replay",true],
  ["PriorityAlpha","Обучение","Степень приоритета PER alpha",0.6,0,1,false],
  ["PriorityBeta","Обучение","Начальная поправка PER beta",0.4,0,1,false],
  ["PriorityEpsilon","Обучение","Минимум приоритета PER epsilon",0.00001,0.000001,1,false],
  ["Policy","Стратегия","Выбор действия",0],
  ["EpsilonStart","Стратегия","Начальная вероятность epsilon",1,0,1,false],
  ["EpsilonEnd","Стратегия","Конечная вероятность epsilon",0.05,0,1,false],
  ["EpsilonDecaySteps","Стратегия","Шагов снижения epsilon",50000,1,1000000000,true],
  ["RandomProbability","Стратегия","Фиксированная случайность",0.05,0,1,false],
  ["Temperature","Стратегия","Температура Softmax",0.1,0.001,100,false],
  ["CaptureReward","Награды","Захват корпусом",1,-1000,1000,false],
  ["HitReward","Награды","Попадание пулей",0,-1000,1000,false],
  ["StepReward","Награды","Шаг",-0.001,-1000,1000,false],
  ["CollisionReward","Награды","Столкновение",0,-1000,1000,false],
  ["ShotReward","Награды","Выстрел",-0.01,-1000,1000,false],
  ["TimeoutReward","Награды","Лимит эпизода",0,-1000,1000,false],
  ["ApproachReward","Награды","Приближение",false],
  ["ApproachScale","Награды","Коэффициент приближения",0.00009,0,100,false],
  ["ApproachMinimum","Награды","Минимум приближения",-1,-10000,0,false],
  ["EvaluationInterval","Оценка","Оценивать каждые N шагов",10000,0,1000000000,true],
  ["EvaluationEpisodes","Оценка","Эпизодов оценки",5,1,1000,true],
  ["EvaluationSeed","Оценка","Seed оценки",10001,1,2147483647,true],
  ["PlaybackTemperature","Оценка","Температура оценки и показа",0,0,100,false],
  ["EvaluationActionRepeat","Оценка","Повтор действия",1,1,16,true]
];

export const sensors = ['Координаты', 'Угол и расстояние', 'Лидар', 'Сетка'];
const choices = {
  Sensor: sensors, Device: ['CPU', 'GPU'], Activation: ['ReLU', 'Leaky ReLU', 'Tanh'],
  Policy: ['ε-жадная', 'Жадная', 'Фиксированная случайность', 'Линейная случайность', 'Softmax']
};
const groups = ['Эксперимент', 'Нейросеть', 'Среда', 'Сенсоры', 'Обучение', 'Стратегия', 'Награды', 'Оценка'];
const presets = [
  ['Лидар', {Sensor:2, TargetCount:8}],
  ['Координаты', {Sensor:0, HiddenLayers:[32,32], TargetCount:4}],
  ['Сетка', {Sensor:3, HiddenLayers:[128,64], TargetCount:8}],
];
const defaultSettings = () => Object.fromEntries(fields.map(([key,,,v]) => [key, v]));
const keyPrefix = 'tanksai.web.draft.v1:';
export function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function showValue(key, value) {
  if (value == null) return '—';
  if (choices[key]) return choices[key][value] || '—';
  if (Array.isArray(value)) return value.join(' × ');
  if (typeof value === 'boolean') return value ? 'Да' : 'Нет';
  return String(value);
}

export function settingsPanel(settings) {
  const body = el('div');
  for (const group of groups) {
    const section = el('details'), list = el('dl', null, 'settings');
    section.append(el('summary', group), list);
    for (const [key, g, label] of fields) if (group === g && (key in settings || key === 'Device')) {
      list.append(el('dt', label), el('dd', showValue(key, settings[key] ?? 0)));
    }
    if (group === 'Среда') {
      list.append(el('dt', 'Стены (x, y, ширина, высота)'), el('dd', settings.UsePythonL1Layout ? 'Карта L1' :
        settings.Walls?.map(w => [w.X, w.Y, w.Width, w.Height].join(', ')).join('\n') || 'Нет'));
    }
    body.append(section);
  }
  return body;
}

function buildFields() {
  const panel = document.querySelector('#fields');
  for (const group of groups) {
    const section = el('details'), grid = el('div', null, 'fields');
    section.open = group === 'Эксперимент' || group === 'Нейросеть';
    section.append(el('summary', group), grid);
    for (const [key, g, label, value, min, max, integer] of fields) {
      if (group !== g) continue;
      const row = el('label', key === 'HiddenLayers' ? label + ' · от 1 до 6, через запятую' : label);
      const input = el(choices[key] ? 'select' : 'input');
      input.name = key;
      if (choices[key]) {
        choices[key].forEach((item, i) => input.add(new Option(item, i)));
      } else if (typeof value === 'boolean') {
        row.className = 'check'; input.type = 'checkbox'; row.prepend(input);
      } else if (key === 'HiddenLayers') {
        row.className = 'wide'; input.required = true; input.placeholder = '64, 64';
      } else {
        input.type = 'number'; input.step = integer ? '1' : 'any'; input.required = true;
        input.min = min; input.max = max;
      }
      if (!input.parentNode) row.append(input);
      grid.append(row);
    }
    if (group === 'Среда') {
      const row = el('label', 'Свои стены · по одной на строку (x, y, ширина, высота)', 'wide');
      const area = el('textarea');
      area.name = 'Walls'; area.rows = 3; area.maxLength = 10000; area.placeholder = '120, 80, 60, 180';
      row.append(area); grid.append(row);
    }
    panel.append(section);
  }
}
export function rayCount(s) {
  const rays = 2 * s.LidarLevel + 1;
  return rays + (s.LidarMirrored ? rays - (s.LidarAngle === 90 ? 2 : 0) : 0);
}
function dimension(s) {
  const n = [4, 2, rayCount(s) * 2, Math.floor(s.GridWidth / s.GridCellSize) * Math.floor(s.GridHeight / s.GridCellSize)][s.Sensor];
  return s.LidarOnly ? n : n + 6 + (s.Sensor === 2 && s.LidarPosition ? 2 : 0);
}

function check(values) {
  const s = values;
  if (!s.Name || s.Name.length > 200) return ['Name', 'Укажите название до 200 символов.'];
  for (const [key,, label, value, min, max, integer] of fields) {
    const v = s[key];
    if (key === 'HiddenLayers') {
      if (!Array.isArray(v) || !v.length || v.length > 6 || v.some(x => !Number.isInteger(x) || x < 4 || x > 512))
        return [key, 'Укажите от 1 до 6 слоёв, в каждом от 4 до 512 нейронов.'];
    } else if (typeof value === 'boolean') {
      if (typeof v !== 'boolean') return [key, 'Проверьте переключатель «' + label + '».'];
    } else if (choices[key]) {
      if (!Number.isInteger(v) || !choices[key][v]) return [key, 'Выберите значение поля «' + label + '».'];
    } else if (!Number.isFinite(v) || (integer && !Number.isInteger(v)) || v < min || v > max)
      return [key, label + ' — ' + (integer ? 'целое число ' : 'число ') + 'от ' + min + ' до ' + max + '.'];
  }
  if (s.BatchSize > s.WarmupSteps || s.WarmupSteps > s.ReplayCapacity)
    return ['WarmupSteps', 'Прогрев должен быть не меньше минибатча и не больше ёмкости replay.'];
  if (s.EpsilonEnd > s.EpsilonStart) return ['EpsilonEnd', 'Конечное ε не должно превышать начальное.'];
  if (s.MoveSpeed > s.TankSize) return ['MoveSpeed', 'Скорость не должна превышать размер танка.'];
  if (2 * Math.max(s.TankSize, s.TargetSize) >= Math.min(s.Width, s.Height))
    return ['Width', 'Увеличьте арену с учётом размеров танка и цели.'];
  if (s.LidarOnly && (s.Sensor !== 2 || s.LidarPosition)) return ['LidarOnly', 'Для режима «Только лучи» выберите лидар и выключите передачу координат.'];
  if (s.GridCellSize > Math.min(s.GridHeight, s.GridWidth)) return ['GridCellSize', 'В сетке должна поместиться хотя бы одна клетка.'];
  if (dimension(s) > 8192) return ['GridCellSize', 'Больше 8192 входов. Увеличьте размер клетки.'];
  if (dimension(s) * s.ReplayCapacity * 8 > 1073741824) return ['ReplayCapacity', 'Память replay превышает 1 ГиБ. Уменьшите ёмкость.'];
  if (s.Walls.length > 128 || s.Walls.some(w => !w || ![w.X,w.Y,w.Width,w.Height].every(Number.isFinite) ||
      Math.min(w.X,w.Y) < 0 || Math.min(w.Width,w.Height) <= 0 || w.X + w.Width > s.Width || w.Y + w.Height > s.Height))
    return ['Walls', 'Укажите до 128 прямоугольников внутри арены. В каждой строке четыре числа через запятую.'];
  if (s.RandomizeWalls && (!s.Walls.length || s.UsePythonL1Layout)) return ['RandomizeWalls', 'Для перестановки стен выключите L1 и добавьте собственные стены.'];
}

export function builder() {
  buildFields();
  const form = document.querySelector('#config'), ui = form.elements;
  const list = document.querySelector('#drafts'), status = document.querySelector('#saved');
  const error = document.querySelector('#validation'), copy = document.querySelector('#duplicate');
  const demo = arena(document.querySelector('#sim'));
  let active = '', dirty = false;
  function refresh() {
    list.length = 1;
    try {
      for (let i = 0; i < localStorage.length; i++) {
        const key = localStorage.key(i);
        if (!key?.startsWith(keyPrefix)) continue;
        try {
          const item = JSON.parse(localStorage.getItem(key));
          if (typeof item?.Name === 'string') list.add(new Option(item.Name.slice(0,200), key));
        } catch { /* Повреждённую запись оставляем в хранилище. */ }
      }
      list.value = active;
    } catch { status.textContent = 'Хранилище браузера недоступно. Разрешите локальное сохранение.'; }
  }
  function load(values, key = '') {
    const s = {...defaultSettings(), ...values};
    ui.Name.value = s.Name;
    for (const [field] of fields) {
      const input = ui[field];
      if (input.type === 'checkbox') input.checked = s[field];
      else input.value = field === 'HiddenLayers' ? s[field].join(', ') : s[field];
    }
    ui.Walls.value = (s.Walls || []).map(w => [w.X,w.Y,w.Width,w.Height].join(', ')).join('\n');
    active = key; list.value = key; dirty = false;
    copy.hidden = !key; document.querySelector('#save').textContent = key ? 'Сохранить изменения' : 'Сохранить на устройстве';
    error.hidden = true; status.textContent = ''; demo.reset(s);
  }
  function read() {
    const s = {Name:ui.Name.value.trim(), Walls:[]};
    for (const [key] of fields) {
      const input = ui[key];
      if (input.type === 'checkbox') s[key] = input.checked;
      else if (key === 'HiddenLayers') s[key] = input.value.trim().split(/\s*[,×xх]\s*|\s+/).map(Number);
      else s[key] = input.value === '' ? NaN : Number(input.value);
    }
    for (const line of ui.Walls.value.split('\n')) if (line.trim()) {
      const parts = line.trim().split(/\s*,\s*/);
      const [X,Y,Width,Height] = parts.map(Number);
      s.Walls.push(parts.length === 4 && parts.every(Boolean) ? {X,Y,Width,Height} : null);
    }
    return s;
  }
  function allowChange() { return !dirty || window.confirm('Заменить несохранённые изменения в конструкторе?'); }
  function save(asCopy) {
    const s = read(), invalid = check(s);
    if (invalid) {
      const [key, message] = invalid, input = ui[key];
      const group = input.closest('details');
      if (group) group.open = true;
      error.hidden = false; error.textContent = message;
      input.focus(); input.setCustomValidity(message); input.reportValidity(); input.setCustomValidity('');
      return;
    }
    try {
      const id = !asCopy && active ? active : keyPrefix + crypto.randomUUID();
      if (asCopy) s.Name = s.Name.slice(0,191) + ' · копия';
      localStorage.setItem(id, JSON.stringify(s));
      load(s, id); refresh();
      status.textContent = 'Черновик «' + s.Name + '» сохранён в этом браузере.';
    } catch {
      error.hidden = false; error.textContent = 'Не удалось сохранить черновик. Проверьте разрешения браузера и доступное место.';
    }
  }
  form.onsubmit = e => { e.preventDefault(); save(false); };
  form.oninput = () => { dirty = true; status.textContent = ''; error.hidden = true; };
  form.onchange = () => { const s = read(); if (!check(s)) demo.reset(s); };
  copy.onclick = () => save(true);
  for (const [name, values] of presets) {
    const button = el('button', name); button.type = 'button';
    button.onclick = () => { if (allowChange()) load({...values, Name:'DQN · ' + name}); };
    document.querySelector('#presets').append(button);
  }
  document.querySelector('#new-draft').onclick = () => { if (allowChange()) load({Name:'Новый эксперимент'}); };
  list.onchange = () => {
    if (!allowChange()) { list.value = active; return; }
    if (!list.value) return load({Name:'Новый эксперимент'});
    try {
      const item = JSON.parse(localStorage.getItem(list.value));
      if (!item || typeof item.Name !== 'string' || !Array.isArray(item.Walls) || check(item)) throw new Error();
      load(item, list.value);
    } catch { list.value = active; error.hidden = false; error.textContent = 'Черновик не удалось прочитать. Исходная запись сохранена.'; }
  };
  load({Name:'Новый эксперимент', TargetCount:8}); refresh();
  return function useExperiment(experiment) {
    if (!allowChange()) return;
    load({...experiment.settings, Name: 'Копия · ' + experiment.name});
    status.textContent = 'Скопированы настройки ' + experiment.id + '. Данные архива сохранятся без изменений.';
    location.hash = 'constructor';
  };
}
