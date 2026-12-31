// The page: forms, pictures and charts. All sums live in sums.js, all numbers in data/.
import { byYearAndRate, ifSoldFor, outlookAt, search, soFar, target, valueOf, yearly } from './sums.js';

const $ = (id) => document.getElementById(id);
const START = { name: '684B CHOA CHU KANG CRESCENT', type: '4 ROOM' }; // shown first, so the page is never empty
const EXAMPLES = [['1D CANTONMENT ROAD', 'The Pinnacle'], ['ANG MO KIO AVENUE 3 (ANY BLOCK)', 'Ang Mo Kio Ave 3'], ['BISHAN (WHOLE TOWN)', 'All of Bishan']];
const PLACE_ERROR = { street: 5, town: 9 };
const PLACE_ERROR_LEASE_KNOWN = { street: 4, town: 5 }; // average errors in %, on 300 sales from Oct to Dec 2025
const DOTS = 300; // a town has thousands of sales: enough dots to see the pattern
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** Make an element. Text always goes in as text, never as HTML. */
function el(tag, attrs = {}, ...children) {
  const svg = ['svg', 'path', 'line', 'circle', 'text', 'g', 'rect'].includes(tag);
  const node = svg ? document.createElementNS('http://www.w3.org/2000/svg', tag) : document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (value === true) node.setAttribute(key, '');
    else if (value !== false && value != null) node.setAttribute(key, value);
  }
  node.append(...children.flat(2).filter((c) => c != null));
  return node;
}
const b = (text) => el('strong', {}, text);

/** Nearest thousand: more digits would suggest precision we do not have. */
const money = (x) => (x < 0 ? '−' : '') + (Math.abs(x) >= 999500 ? `$${(Math.abs(x) / 1e6).toFixed(2)}m` : `$${Math.round(Math.abs(x) / 1000)}k`);
const signed = (x) => (x >= 0 ? '+' : '') + money(x);
const plural = (years) => `${years} year${years === 1 ? '' : 's'}`;
const exact = (x) => (x < 0 ? '−$' : '$') + Math.round(Math.abs(x)).toLocaleString('en');
const percent = (x, digits = 0) => `${x < 0 ? '−' : '+'}${Math.abs(100 * x).toFixed(digits)}%`;
const title = (text) => text.toLowerCase().replace(/(^|[\s(/])([a-z])/g, (_, a, c) => a + c.toUpperCase()).replace(/\b\d+[a-z]\b/g, (x) => x.toUpperCase());
const sentence = (text) => text[0] + text.slice(1).toLowerCase();

function table(head, rows, classes = []) {
  return el('div', { class: 'scroll' }, el('table', {},
    head && el('thead', {}, el('tr', {}, head.map((h) => el('th', { scope: 'col' }, h)))),
    el('tbody', {}, rows.map(([name, ...cells], i) => el('tr', { class: classes[i] }, el('th', { scope: 'row' }, name), cells.map((c) => el('td', {}, c)))))));
}

const dateOf = (month) => `${MONTHS[month % 12]} ${2017 + Math.floor(month / 12)}`;

// ---------- data ----------
const files = new Map();
let common;
let places;

/** Fetch a file once. A failure is forgotten, so trying again works. */
function load(name) {
  if (!files.has(name)) {
    const found = fetch(`data/${name}.json`).then((r) => {
      if (!r.ok) throw new Error(`${name}: ${r.status}`);
      return r.json();
    });
    found.catch(() => files.delete(name));
    files.set(name, found);
  }
  return files.get(name);
}

function listPlaces() {
  const out = [];
  const put = (name, kind, town, road = name) => out.push({
    name, kind, town, words: name.replace(/[()]/g, '').split(' '), initials: road.split(' ').map((w) => w[0]).join(''),
  });
  for (const [name, file] of common.towns) put(`${name} (WHOLE TOWN)`, 'town', file, name);
  for (const [road, town, sold] of common.streets) if (sold) put(`${road} (ANY BLOCK)`, 'street', common.towns[town][1], road);
  for (const [road, town, , blocks] of common.streets) for (const block of blocks) put(`${block} ${road}`, 'block', common.towns[town][1], road);
  return out;
}

// ---------- form parts ----------
let made = 0;
function slider(label, { min, max, step = 1, value, show = String, disabled = false }, change) {
  const id = `s${++made}`;
  const out = el('output', { for: id }, show(value));
  const input = el('input', { type: 'range', id, min, max, step, disabled, 'aria-valuetext': show(value) });
  input.value = value;
  input.addEventListener('input', () => {
    out.textContent = show(+input.value);
    input.setAttribute('aria-valuetext', show(+input.value));
    change(+input.value);
  });
  return el('div', { class: 'slider' }, el('div', { class: 'top' }, el('label', { for: id }, label), out), input);
}

function select(label, options, value, change, show = String) {
  const box = el('select', { onchange: () => change(box.value) }, options.map((o) => el('option', { value: o, selected: o === value }, show(o))));
  return el('label', {}, label, box);
}

function number(label, value, max, change, disabled = false, step = 'any') {
  const box = el('input', { type: 'number', inputmode: 'decimal', min: 0, max, step, value, disabled });
  box.addEventListener('input', () => {
    if (box.value !== '' && box.validity.valid) change(+box.value);
  });
  return el('label', {}, label, box);
}

function segments(names, chosen, change) {
  const buttons = names.map((name) => el('button', { type: 'button', 'aria-pressed': String(name === chosen), onclick: () => {
    buttons.forEach((x) => x.setAttribute('aria-pressed', String(x.textContent === name)));
    change(name);
  } }, name));
  return el('div', { class: 'seg' }, buttons);
}

/** The search box. Calls change(place), or change(null) when emptied. */
function finder(label, change) {
  const id = `f${++made}`;
  const input = el('input', { id, type: 'text', role: 'combobox', autocomplete: 'off', spellcheck: 'false', 'aria-autocomplete': 'list',
    'aria-expanded': 'false', 'aria-controls': `${id}-list`, placeholder: 'Block, street or town' });
  const list = el('ul', { id: `${id}-list`, class: 'list', role: 'listbox', 'aria-label': label, hidden: true });
  let found = [];
  let at = 0;
  let chosen = null;
  const shut = () => {
    list.hidden = true;
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
  };
  const mark = (i) => {
    at = i;
    [...list.children].forEach((li, n) => li.setAttribute('aria-selected', String(n === at)));
    if (found.length) {
      input.setAttribute('aria-activedescendant', `${id}-${at}`);
      list.children[at].scrollIntoView({ block: 'nearest' });
    }
  };
  const open = (text) => {
    found = search(text, places, common.abbreviations);
    list.replaceChildren(...(found.length
      ? found.map((p, i) => el('li', { role: 'option', id: `${id}-${i}`, onpointerdown: (e) => e.preventDefault(), onclick: () => pick(p) }, title(p.name)))
      : [el('li', { class: 'none', role: 'option', 'aria-disabled': 'true' }, 'Nothing found. Try the street name, or just the town.')]));
    list.hidden = false;
    input.setAttribute('aria-expanded', 'true');
    list.scrollTop = 0;
    mark(0);
  };
  const show = (place) => {
    chosen = place;
    input.value = place ? title(place.name) : '';
    shut();
  };
  const pick = (place) => {
    show(place);
    change(place);
  };
  input.addEventListener('focus', () => { input.select(); open(''); });
  input.addEventListener('click', () => { if (list.hidden) open(''); });
  input.addEventListener('input', () => open(input.value));
  input.addEventListener('blur', () => (input.value.trim() ? show(chosen) : chosen && pick(null)));
  input.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      if (list.hidden) open('');
      else if (found.length) mark((at + (e.key === 'ArrowDown' ? 1 : found.length - 1)) % found.length);
    } else if (e.key === 'Enter' && !list.hidden) {
      e.preventDefault();
      if (found.length) pick(found[at]);
    } else if (e.key === 'Escape') show(chosen);
  });
  return { node: el('div', { class: 'find' }, el('label', { for: id }, label), input, list), show };
}

/** Replace what is in a box without losing the keyboard's place on a button. */
function swap(box, ...nodes) {
  const held = box.contains(document.activeElement) && document.activeElement;
  box.replaceChildren(...nodes);
  if (held) [...box.querySelectorAll(held.tagName)].find((x) => (held.type === 'button' ? x.textContent === held.textContent : x.type === held.type))?.focus({ preventScroll: true });
}

function check(label, on, change) {
  const box = el('input', { type: 'checkbox', checked: on, onchange: () => change(box.checked) });
  return el('label', { class: 'check' }, box, label);
}

const leaseGroup = (years) => String(Math.floor(years / 10) * 10);
const leaseName = (group) => (group === '' ? 'Any' : `${group} to ${+group + 9}`);

// ---------- charts ----------
/** Draw into a box now and whenever its width changes. */
function chart(label, height, draw) {
  const box = el('div', { class: 'chart', style: `min-height:${height}px` }); // keeps the page from jumping on redraw
  const tip = el('div', { class: 'tip', hidden: true });
  let width = 0;
  new ResizeObserver(([entry]) => {
    const now = Math.round(entry.contentRect.width);
    if (!now || now === width) return;
    width = now;
    const svg = el('svg', { viewBox: `0 0 ${width} ${height}`, height, role: 'img', 'aria-label': label });
    box.replaceChildren(svg, tip);
    draw(svg, width, height, (x, y, ...lines) => {
      tip.hidden = !lines.length;
      if (!lines.length) return;
      tip.replaceChildren(...lines.map((line) => el('div', {}, line)));
      tip.style.left = `${Math.max(0, Math.min(x + 12, width - tip.offsetWidth))}px`;
      tip.style.top = `${Math.max(0, y - tip.offsetHeight - 12)}px`;
    });
  }).observe(box);
  return box;
}

/** Round numbers covering low to high, about `count` of them. */
function ticks(low, high, count = 7) {
  const rough = (high - low) / count;
  const size = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((m) => m * size).find((s) => s >= rough);
  return Array.from({ length: Math.floor(high / step) - Math.ceil(low / step) + 1 }, (_, i) => (Math.ceil(low / step) + i) * step);
}

/** Scales, grid and axis labels shared by both line charts. */
function frame(svg, width, height, xRange, values, xTicks, right) {
  const [low, high] = [Math.min(...values), Math.max(...values)];
  const gap = (high - low || high) * 0.06;
  const box = { left: 52, right: width - right, top: 10, bottom: height - 28 };
  const x = (v) => box.left + (v - xRange[0]) / (xRange[1] - xRange[0]) * (box.right - box.left);
  const y = (v) => box.bottom - (v - low + gap) / (high - low + 2 * gap) * (box.bottom - box.top);
  for (const t of ticks(low, high)) {
    svg.append(el('line', { x1: box.left, x2: box.right, y1: y(t), y2: y(t), stroke: 'var(--line)' }),
      el('text', { x: box.left - 8, y: y(t) + 4, 'text-anchor': 'end' }, t >= 1e6 ? `$${+(t / 1e6).toFixed(2)}m` : `$${Math.round(t / 1000)}k`));
  }
  for (const [at, text] of xTicks) svg.append(el('text', { x: x(at), y: height - 6, 'text-anchor': 'middle' }, text));
  return { x, y, box };
}
const path = (points) => points.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join('');
const line = (points, dash) => el('path', { d: path(points), fill: 'none', stroke: 'var(--up)', 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-dasharray': dash ? '5 4' : null });
const dot = (x, y) => el('circle', { cx: x, cy: y, r: 5, fill: 'var(--up)', stroke: 'var(--bg)', 'stroke-width': 2 });

/** Labels at the right end, pushed apart so they never overlap. */
function endLabels(svg, x, items) {
  let last = -Infinity;
  for (const [y, text] of items.sort((p, q) => p[0] - q[0])) {
    last = Math.max(y + 4, last + 16);
    svg.append(el('text', { x: x + 9, y: last }, text));
  }
}

/** Let people press or drag on a chart to choose a year. */
function pickYear(svg, x, first, last, change) {
  const at = (e) => {
    const px = e.clientX - svg.getBoundingClientRect().left;
    const share = (px - x(first)) / (x(last) - x(first));
    change(Math.min(last, Math.max(first, Math.round(first + share * (last - first)))));
  };
  svg.addEventListener('pointerdown', (e) => { at(e); if (e.pointerType === 'mouse') svg.setPointerCapture(e.pointerId); });
  svg.addEventListener('pointermove', (e) => { if (e.buttons) at(e); });
}

function reasonBars(reasons) {
  const low = Math.min(0, ...reasons.map((r) => r[1]));
  const high = Math.max(0, ...reasons.map((r) => r[1]));
  // Leave room for the numbers, but no empty half when everything points the same way
  const [before, after] = [low < 0 ? 26 : 0, high > 0 ? 26 : 0];
  const scale = (100 - before - after) / (high - low || 1);
  const zero = before - low * scale;
  return el('div', { class: 'bars' }, reasons.map(([name, x]) => {
    const size = Math.abs(x) * scale;
    const place = x >= 0 ? `left:${zero}%` : `right:${100 - zero}%`;
    const text = x >= 0 ? `left:calc(${zero + size}% + 8px)` : `right:calc(${100 - zero + size}% + 8px)`;
    return el('div', {}, el('span', {}, name), el('div', { class: 'bar' }, el('i', { class: x < 0 ? 'neg' : null, style: `${place};width:${size}%` }), el('b', { style: text }, signed(x))));
  }));
}

// ---------- the flat, shared by the Price and Profit pages ----------
let flat = null; // { place, type, record, file, lease, floor, area, notes, value }
let finding;
let turn = 0; // ignore answers that arrive after another choice
let saving = 0;

const pack = (text) => encodeURIComponent(String(text).replace(/ /g, '_'));
const unpack = (text) => decodeURIComponent(text).replace(/_/g, ' ');

/** Keep the flat in the address bar, so a link or a refresh brings it back. */
function saveLink() {
  clearTimeout(saving); // browsers limit how often this may change, so wait for the slider to stop
  saving = setTimeout(() => {
    const [page] = route();
    if (flat && ['price', 'profit'].includes(page)) history.replaceState(null, '', `#${[page, flat.place.name, flat.type, flat.floor, +flat.area.toFixed(1), flat.lease].filter((x) => x !== '').map(pack).join('/')}`);
  }, 300);
}

async function choose(place, wanted = {}) {
  const mine = ++turn;
  finding.show(place);
  if (!place) return;
  let file;
  try {
    file = await load(place.town);
  } catch {
    if (mine === turn) $('told').replaceChildren(el('p', { class: 'note' }, 'Could not load the prices. Check your connection. '), el('button', { type: 'button', onclick: () => choose(place, wanted) }, 'Try again'));
    return;
  }
  if (mine !== turn) return;
  const types = file.flats[place.name];
  setType(place, file, wanted.type in types ? wanted.type : '4 ROOM' in types ? '4 ROOM' : Object.keys(types).sort()[0], wanted);
}

function setType(place, file, type, { floor, area, lease = '' } = {}) {
  const all = file.flats[place.name];
  const groups = all[type].by_lease; // streets and towns whose blocks differ in age
  const record = groups?.[lease] ?? all[type];
  const [small, large] = [record.sizes[0], record.sizes[record.sizes.length - 1]];
  const within = (x, low, high) => Math.min(high, Math.max(low, x));
  flat = {
    place, type, record, file, lease: groups?.[lease] ? lease : '', notes: record.notes.map((n) => file.notes[n]),
    floor: within(Math.round(floor) || Math.max(1, Math.floor(record.floors / 2)), 1, record.floors), area: within(area || record.usual, small, large),
  };
  const floors = record.floors > 1 && slider(`Floor (1 to ${record.floors})`, { min: 1, max: record.floors, value: flat.floor }, (x) => setFloor(x));
  const size = large - small >= 1 && slider('Size', { min: small, max: large, value: flat.area, show: (x) => `${Math.round(x)} sqm` }, (x) => { flat.area = x; update(); });
  swap($('choices'), ...[
    segments(Object.keys(all).sort().map(sentence), sentence(type), (t) => setType(place, file, t.toUpperCase(), { floor: flat.floor })),
    groups && select('Years of lease left', ['', ...Object.keys(groups)], flat.lease, (x) => setType(place, file, type, { floor: flat.floor, lease: x }), leaseName),
    (floors || size) && el('div', { class: 'pair' }, [floors, size].filter(Boolean)),
  ].filter(Boolean));
  const input = floors && floors.querySelector('input');
  const building = drawBlock(place, record.floors, (x) => { input.value = x; input.dispatchEvent(new Event('input')); });
  $('picture').replaceChildren(building.node);
  const setFloor = (x) => { flat.floor = x; building.show(x); update(); };
  building.show(flat.floor);
  update(true);
}

let frameWaiting = 0;
function update(another = false) {
  flat.value = valueOf(flat.record, flat.floor, flat.area, common);
  showPrice();
  saveLink();
  cancelAnimationFrame(frameWaiting); // the rest is heavier, so draw it once per frame while a slider moves
  frameWaiting = requestAnimationFrame(() => { showMore(another); profit.setFlat(); });
}

/** The block, with as many floors as the real one. Press a floor to choose it. */
function drawBlock(place, floors, pick) {
  const [ground, left, side, right] = [560, 64, 60, 400];
  const tall = Math.min(26, 470 / (floors + 1.5));
  const deck = Math.max(14, tall * 1.3); // the open ground floor
  const top = ground - deck - floors * tall;
  const box = (x, y, width, height, fill, more = {}) => el('rect', { x, y, width, height, fill, ...more });
  const yOf = (floor) => ground - deck - floor * tall;
  const front = left + side;
  const [cols, pane] = [7, (right - front) / 7];
  const windows = Array.from({ length: floors * cols }, (_, i) => {
    const [floor, col] = [Math.floor(i / cols) + 1, i % cols];
    return box(front + col * pane + pane * 0.16, yOf(floor) + tall * 0.2, pane * 0.68, tall * 0.52, (floor * 7 + col * 5) % 11 < 4 ? 'var(--lit)' : 'var(--glass)');
  });
  const lit = el('g', {}, box(left, 0, right - left, tall, 'var(--pick)'), Array.from({ length: cols }, (_, c) => box(front + c * pane + pane * 0.16, tall * 0.2, pane * 0.68, tall * 0.52, '#10222e')));
  const tag = el('text', { x: left - 8, 'text-anchor': 'end', 'font-size': 16, 'font-weight': 800, fill: 'var(--ink)' });
  const sign = place.kind === 'block' ? place.name.split(' ')[0] : 'HDB';
  const tree = (x, r) => [box(x - 3, ground - r * 1.5, 6, r * 1.5, '#6b4a33'), el('circle', { cx: x, cy: ground - r * 1.9, r, fill: 'var(--grass)' })];
  const node = el('svg', { viewBox: `-14 ${top - 26} 454 ${586 - top}`, preserveAspectRatio: 'xMidYMax', 'aria-hidden': 'true' }, // the floor slider does the same for keyboards and screen readers
    box(4, 330, 70, 230, 'var(--far)'), box(372, 270, 68, 290, 'var(--far)'),
    box(left + 90, top - 16, 60, 16, 'var(--wall)'), box(left, top - 5, right - left, 6, 'var(--wall)'),
    box(left, top, side, floors * tall + deck, 'var(--wall)'), box(front, top, right - front, floors * tall, 'var(--face)'),
    Array.from({ length: floors }, (_, i) => box(front, yOf(i + 1) + tall * 0.88, right - front, Math.max(1, tall * 0.12), 'var(--far)')), windows,
    Array.from({ length: cols + 1 }, (_, i) => box(Math.min(right - 8, front + i * pane), ground - deck, 8, deck, 'var(--face)')), lit,
    el('text', { x: left + side / 2, y: top + 30, 'text-anchor': 'middle', 'font-size': sign.length > 3 ? 19 : 23, 'font-weight': 800, fill: '#fff' }, sign),
    tag, tree(28, 20), tree(418, 24));
  const at = (e) => {
    const { y } = new DOMPoint(e.clientX, e.clientY).matrixTransform(node.getScreenCTM().inverse());
    pick(Math.min(floors, Math.max(1, Math.ceil((ground - deck - y) / tall))));
  };
  if (floors > 1) {
    node.addEventListener('click', at);
    node.addEventListener('pointermove', (e) => { if (e.buttons && e.pointerType === 'mouse') at(e); });
  }
  return { node, show(floor) {
    lit.setAttribute('transform', `translate(0 ${yOf(floor)})`);
    tag.setAttribute('y', yOf(floor) + tall / 2 + 6);
    tag.textContent = `Floor ${floor}`;
  } };
}

// ---------- price ----------
/** Sales since 2017 of this flat type in the block, street or town, latest first. */
async function pastSales(flat) {
  const all = await load(`${flat.place.town}-sales`);
  const road = flat.place.name.replace(/ \(.*/, '');
  const inside = { block: (a) => a === flat.place.name, street: (a) => a.slice(a.indexOf(' ') + 1) === road, town: () => true }[flat.place.kind];
  const sameLease = (a) => flat.lease === '' || leaseGroup(flat.file.flats[a]?.[flat.type]?.lease) === flat.lease;
  const found = Object.entries(all).filter(([a]) => inside(a) && sameLease(a))
    .flatMap(([address, types]) => (types[flat.type] ?? []).map(([month, floor, area, price]) => ({ address, month, floor, area, price })));
  return found.sort((p, q) => q.month - p.month);
}

function showPrice() {
  const { value: v, place, record } = flat;
  const facts = place.kind === 'block'
    ? `${Math.round(v.lease)} years of lease left, ${record.km.toFixed(1)} km from ${title(record.mrt)} MRT.`
    : `The median of ${v.blocks} block${v.blocks === 1 ? '' : 's'} with ${v.leases[0] === v.leases[1] ? `about ${v.leases[0]}` : `${v.leases[0]} to ${v.leases[1]}`} years of lease left. Without the exact block, expect to be about ${(flat.lease === '' ? PLACE_ERROR : PLACE_ERROR_LEASE_KNOWN)[place.kind]}% off.`;
  $('told').replaceChildren(
    el('p', { class: 'big' }, money(v.price.price), el('small', {}, 'today')),
    el('p', {}, 'Likely between ', b(money(v.price.low)), ' and ', b(money(v.price.high)), `. ${facts}`),
    ...flat.notes.map((n) => el('p', { class: 'note' }, n)),
    el('a', { class: 'button', href: '#profit' }, 'What must I sell it for?'));
}

const later = { years: 5, scenario: '', real: false }; // kept when the flat changes
let past = []; // sales shown as dots

function showMore(another) {
  const { value: v } = flat;
  if (another || !$('why')) {
    past = [];
    $('more').replaceChildren(
      el('h2', {}, 'Why this price'), el('div', { id: 'why' }),
      el('h2', { class: 'gap' }, 'What it could be worth later'), el('div', { id: 'later' }), el('div', { id: 'sold' }));
    const mine = turn;
    const chosen = flat;
    pastSales(flat).then((sales) => {
      if (mine !== turn || chosen !== flat) return;
      const every = Math.ceil(sales.length / DOTS);
      past = sales.filter((_, i) => i % every === 0);
      showLater();
      if (!sales.length) return;
      const block = flat.place.kind === 'block' ? [] : ['Block'];
      $('sold').replaceChildren(el('details', { class: 'gap' }, el('summary', {}, `Latest sales ${flat.place.kind === 'block' ? 'in this block' : 'here'}`), table(['Sold', ...block, 'Floors', 'Sqm', 'Price'],
        sales.slice(0, 12).map((s) => [dateOf(s.month), ...block.map(() => title(s.address)), `${s.floor} to ${s.floor + 2}`, String(+s.area.toFixed(1)), exact(s.price)]))));
    }).catch(() => {});
  }
  $('why').replaceChildren(el('p', {}, `The average flat sells for ${money(v.average)}. This is what moves yours up or down from there.`), reasonBars(v.reasons));
  showLater();
}

/** Weak, middle and strong prices in some years, for the chosen scenario and kind of money. */
function priceIn(years) {
  const v = flat.value;
  const { inflation } = common.outlook;
  const scenario = v.whatIf.find((s) => s.name === later.scenario);
  const shrink = later.real ? Math.exp(-inflation * years) : 1;
  const p = outlookAt(v, years);
  // The past period plays out over the first 5 years, then growth returns to normal
  return { low: p.low * shrink, high: p.high * shrink, mid: p.mid * shrink * Math.exp((scenario?.change ?? 0) * Math.min(1, years / 5)) };
}

function showLater() {
  const v = flat.value;
  const words = el('div', { 'aria-live': 'polite' });
  const again = v.whatIf.map((s) => [`Like ${s.period}`, s]);
  const say = () => {
    const p = priceIn(later.years);
    const s = v.whatIf.find((x) => x.name === later.scenario);
    words.replaceChildren(
      el('p', { class: 'num' }, money(p.mid)),
      s ? el('p', {}, `if the next 5 years repeat ${s.period}. ${s.story} Prices ${s.past_real_growth_pct >= 0 ? 'rose' : 'fell'} ${Math.abs(s.past_real_growth_pct)}% after inflation.`)
        : el('p', {}, 'is the middle case. It could be anywhere from ', b(money(p.low)), ' to ', b(money(p.high)), '.'),
      el('p', { class: 'soft' }, `The lease will be down to ${Math.round(v.lease - later.years)} years. Nobody can predict the market, so trust the shaded range more than the line.`));
  };
  const drawing = laterChart((years) => {
    const input = when.querySelector('input');
    input.value = years;
    input.dispatchEvent(new Event('input'));
  });
  const when = slider('Years from now', { min: 1, max: 10, value: later.years }, (x) => { later.years = x; say(); drawing.move(); });
  say();
  swap($('later'),
    el('div', { class: 'seg' }, segments(['As usual', ...again.map(([name]) => name)], again.find(([, s]) => s.name === later.scenario)?.[0] ?? 'As usual', (name) => {
      later.scenario = again.find(([n]) => n === name)?.[1].name ?? '';
      showLater();
    })),
    el('div', { class: 'later' }, el('div', {}, when, words, check('Take out inflation', later.real, (on) => { later.real = on; showLater(); })), drawing.node));
}

/** Past sales, then the outlook opening up from today. Months count from Jan 2017. */
function laterChart(change) {
  const [month, year] = common.month.split(' ');
  const today = (+year - 2017) * 12 + MONTHS.indexOf(month);
  const fan = Array.from({ length: 11 }, (_, years) => ({ at: today + 12 * years, ...priceIn(years) }));
  const end = fan[10];
  const place = flat.place.kind === 'block' ? 'in this block' : 'here';
  let move = () => {};
  const node = chart(`Sales ${place} since 2017, then the possible price for the next 10 years`, 330, (svg, width, height, tip) => {
    const step = width < 560 ? 5 : 2;
    const years = Array.from({ length: 21 }, (_, i) => 2017 + i).filter((x) => (x - 2020) % step === 0 && (x - 2017) * 12 <= end.at);
    const { x, y, box } = frame(svg, width, height, [0, end.at], [...fan.flatMap((p) => [p.low, p.mid, p.high]), ...past.map((s) => s.price)], years.map((t) => [(t - 2017) * 12, t]), 14);
    const [rule, knob] = [el('line', { y1: box.top + 20, y2: box.bottom, stroke: 'var(--ink)', 'stroke-width': 2 }), el('circle', { r: 8, fill: 'var(--pick)', stroke: '#10222e', 'stroke-width': 2 })];
    svg.append(el('path', { d: `${path([...fan.map((p) => [x(p.at), y(p.high)]), ...fan.toReversed().map((p) => [x(p.at), y(p.low)])])}Z`, fill: 'var(--up)', opacity: 0.2 }),
      ...past.map((s) => el('circle', { cx: x(s.month), cy: y(s.price), r: 4, fill: 'var(--soft)', opacity: 0.55 })),
      line(fan.map((p) => [x(p.at), y(p.mid)])), rule, knob,
      el('text', { x: x(today) - 6, y: box.top + 10, 'text-anchor': 'end' }, `Sold ${place}`), el('text', { x: x(today) + 8, y: box.top + 10 }, 'Possible prices'));
    move = () => {
      const p = fan[later.years];
      for (const k of ['x1', 'x2']) rule.setAttribute(k, x(p.at));
      knob.setAttribute('cx', x(p.at));
      knob.setAttribute('cy', y(p.mid));
    };
    move();
    pickYear(svg, (n) => x(today + 12 * n), 1, 10, (n) => { if (n !== later.years) change(n); });
    svg.addEventListener('pointermove', (e) => {
      const area = svg.getBoundingClientRect();
      const [px, py] = [e.clientX - area.left, e.clientY - area.top];
      const near = past.map((s) => [Math.hypot(x(s.month) - px, y(s.price) - py), s]).reduce((p, q) => (q[0] < p[0] ? q : p), [Infinity]);
      if (near[0] > 20) return tip();
      const s = near[1];
      return tip(x(s.month), y(s.price), b(exact(s.price)), `Sold ${dateOf(s.month)}`, title(s.address), `Floors ${s.floor} to ${s.floor + 2}, ${Math.round(s.area)} sqm`);
    });
    svg.addEventListener('pointerleave', () => tip());
  });
  node.classList.add('pickable');
  return { node, move: () => move() };
}

// ---------- profit ----------
const profit = { setFlat() {} };

function startProfit(root) {
  const rules = common.profit;
  const thisYear = new Date().getFullYear();
  const plan = {
    price: 600000, years: 10, bought: null, held: 0, loan: 'HDB loan', loan_share: rules.max_loan, loan_years: 25, buyer: Object.keys(rules.buyers)[0], buying_agent: 0.01, selling_agent: 0.02,
    renovation: 0, monthly_costs: 0, monthly_rent_saved: 0, savings_rate: rules.cpf_rate, profit: 0, cpf_share: 1,
  };
  let priceSet = false;
  let estimate = null;
  let goal = 'money_back';
  const boxes = { about: el('p'), answer: el('div', { class: 'stay', 'aria-live': 'polite' }), controls: el('div', { class: 'controls' }), costs: el('div', { class: 'panel' }), owned: el('div'), wait: el('div'), more: el('div', { class: 'pair' }), grid: el('div'), day: el('div') };
  const useLoan = (loan) => {
    const { first_rate, later_rate, buying_fees, selling_fees } = rules.loans[loan];
    // One slider for the whole loan, so both rates start from the later one. For a past purchase, one for so far and one for now on
    const past_ = plan.bought ? first_rate : later_rate;
    Object.assign(plan, { loan, first_rate: past_, later_rate: past_, rate_ahead: later_rate, buying_fees, selling_fees, loan_share: loan === 'No loan' ? 0 : rules.max_loan, loan_years: 25 });
  };
  useLoan(plan.loan);
  const set = (key, scale = 1) => (x) => { plan[key] = x / scale; draw(); };
  const soonest = () => Math.max(0, rules.min_years - plan.held);
  const setBought = (year) => {
    plan.bought = year;
    plan.held = year ? thisYear - year : 0;
    plan.years = year ? plan.held + soonest() : 10;
    if (!year && estimate) [plan.price, priceSet] = [estimate, false];
    useLoan(plan.loan);
    form();
    draw();
  };

  function form() {
    const none = plan.loan === 'No loan';
    const own = Boolean(plan.bought);
    const rate = (label, value, change) => slider(label, { min: 0, max: 6, step: 0.1, value: +(value * 100).toFixed(1), show: (x) => `${x.toFixed(1)}%`, disabled: none }, (x) => { change(x / 100); draw(); });
    swap(boxes.controls, ...[
      segments(['I am buying now', 'I already own it'], own ? 'I already own it' : 'I am buying now', (name) => setBought(name === 'I am buying now' ? null : plan.bought ?? thisYear - 10)),
      own && select('Year you bought it', Array.from({ length: thisYear - rules.first_year }, (_, i) => String(thisYear - 1 - i)), String(plan.bought), (x) => setBought(+x)),
      slider(own ? 'Price you paid' : 'Price you pay', { min: 50000, max: 2000000, step: 5000, value: plan.price, show: exact }, (x) => { plan.price = x; priceSet = true; draw(); }),
      slider(own ? 'Years from now until you sell' : 'Years until you sell', { min: soonest(), max: 30, value: plan.years - plan.held }, (x) => { plan.years = plan.held + x; draw(); }),
      own ? rate('Loan rate from now on', plan.rate_ahead, (x) => { plan.rate_ahead = x; }) : rate('Loan interest rate', plan.later_rate, (x) => { plan.first_rate = plan.later_rate = plan.rate_ahead = x; }),
      slider('Rent you save each month', { min: 0, max: 6000, step: 100, value: plan.monthly_rent_saved, show: exact }, set('monthly_rent_saved')),
    ].filter(Boolean));
    boxes.more.replaceChildren(...[
      select('How you pay', Object.keys(rules.loans), plan.loan, (loan) => { useLoan(loan); form(); draw(); }),
      select('Who is buying', Object.keys(rules.buyers), plan.buyer, (x) => { plan.buyer = x; draw(); }),
      own && rate('Average loan rate so far', plan.later_rate, (x) => { plan.first_rate = plan.later_rate = x; }),
      slider('Loan, share of the price', { min: 0, max: Math.round(100 * (own ? rules.max_loan_before : rules.max_loan)), step: 5, value: Math.round(plan.loan_share * 100), show: (x) => `${x}%`, disabled: none }, set('loan_share', 100)),
      slider('Renovation', { min: 0, max: 200000, step: 5000, value: plan.renovation, show: exact }, set('renovation')),
      slider('Profit you want', { min: 0, max: 500000, step: 10000, value: plan.profit, show: exact }, set('profit')),
      select('Loan length (years)', Array.from({ length: plan.loan === 'Bank loan' || own ? 26 : 21 }, (_, i) => String(i + 5)), String(plan.loan_years), (x) => { plan.loan_years = +x; draw(); }),
      number('Running costs a month ($)', plan.monthly_costs, 20000, set('monthly_costs')),
      number('Your agent when buying (%)', 100 * plan.buying_agent, 5, set('buying_agent', 100)),
      number('Your agent when selling (%)', 100 * plan.selling_agent, 5, set('selling_agent', 100)),
      number('Legal and admin, buying ($)', plan.buying_fees, 100000, set('buying_fees')),
      number('Legal and admin, selling ($)', plan.selling_fees, 100000, set('selling_fees')),
      number('Savings would earn (%)', 100 * plan.savings_rate, 15, set('savings_rate', 100)),
      number('Paid from CPF (%)', 100 * plan.cpf_share, 100, set('cpf_share', 100)),
    ].filter(Boolean));
  }

  /** 'after 10 years', or for a flat already bought 'if you sell in 2 years'. */
  function when() {
    const ahead = plan.years - plan.held;
    return plan.bought ? `if you sell ${ahead ? `in ${plural(ahead)}` : 'now'}` : `after ${plural(plan.years)}`;
  }

  let waiting = 0;
  function draw() {
    const t = target(plan, rules);
    boxes.answer.replaceChildren(
      el('p', { class: 'big' }, money(t.money_back)),
      el('p', {}, `is the sale price that ${plan.profit ? `makes you ${money(plan.profit)}` : 'gets your money back'} ${when()}. That is `, b(percent(t.money_back / plan.price - 1)), ` in total, or ${percent(yearly(t.money_back, plan), 1)} a year.`),
      el('p', {}, `To beat savings at ${(100 * plan.savings_rate).toFixed(1)}%, sell for `, b(money(t.beat_savings)), '.'),
      plan.bought && !priceSet ? el('p', { class: 'note' }, b('First, set the price you paid. '), `It is at today's estimate, ${exact(plan.price)}, until you do.`) : '');
    cancelAnimationFrame(waiting);
    waiting = requestAnimationFrame(() => rest(t));
  }

  function rest(t) {
    const added = t.money_back - plan.price;
    boxes.costs.replaceChildren(el('h2', {}, `What ${added < 0 ? 'takes' : 'adds'} ${money(Math.abs(added))} ${added < 0 ? 'off' : 'to'} the price you paid`),
      reasonBars([...Object.entries(t.costs), ...(plan.profit ? [['Profit you want', plan.profit]] : [])].sort((p, q) => Math.abs(q[1]) - Math.abs(p[1]))),
      plan.loan_share && !plan.bought ? el('p', { class: 'soft' }, `Your loan costs ${exact(t.first_instalment)} a month.`) : '');
    boxes.owned.replaceChildren(...(plan.bought ? costsSoFar() : []));
    boxes.wait.replaceChildren(...waitLonger(t));
    drawGrid();
    const sold = ifSoldFor(plan, t.money_back, rules);
    boxes.day.replaceChildren(el('p', {}, `If you sell for ${money(t.money_back)}: ${money(sold.loan_left)} repays the loan, ${money(sold.to_cpf)} goes back to your CPF account and `
      + `${sold.cash >= 0 ? `${money(sold.cash)} is left in cash` : `you top up ${money(-sold.cash)} in cash for the selling costs`}. The CPF part is still your money.`));
  }

  /** What a past purchase has cost up to today. */
  function costsSoFar() {
    const s = soFar(plan, rules);
    const today = priceSet && plan.held >= rules.min_years && ifSoldFor({ ...plan, years: plan.held }, flat.value.price.price, rules);
    return [
      el('h2', {}, `Your costs since ${plan.bought}: ${money(s.total)}`),
      reasonBars(Object.entries(s.costs).sort((p, q) => Math.abs(q[1]) - Math.abs(p[1]))),
      el('p', {}, [
        plan.loan_share && `You have repaid about ${money(s.loan_repaid)} of the loan and still owe ${money(s.loan_left)}. `,
        s.cpf_refund && `When you sell, about ${money(s.cpf_refund)} goes back to your CPF account, including interest. `,
        today && b(`Sold today at the estimated ${money(flat.value.price.price)}, you would make ${today.profit >= 0 ? 'a profit' : 'a loss'} of ${money(Math.abs(today.profit))}.`),
      ].filter(Boolean)),
      el('p', { class: 'soft', style: 'margin-bottom:44px' }, `Uses the stamp duty and GST rules of ${plan.bought}. Fees and interest are estimates.`),
    ].filter(Boolean);
  }

  function waitLonger(t) {
    const ahead = outlookAt(flat.value, plan.years - plan.held);
    const verdict = plan.bought && !priceSet ? 'Set the price you paid to find out.'
      : !ahead ? 'The outlook stops at 10 years, so there is nothing to compare this with.'
      : t.money_back <= ahead.low ? 'You need less than even the weak case for this flat, so you would probably get your money back.'
        : t.money_back <= ahead.mid ? 'You need less than the middle case for this flat, but more than the weak one.'
          : t.money_back <= ahead.high ? 'You need more than the middle case for this flat, so there is a real chance of a loss.'
            : 'You need more than even the strong case for this flat, so a loss is likely.';
    return [el('h2', {}, 'Could it really sell for that?'), el('p', {}, verdict, ahead ? ` The outlook for the flat you picked is ${money(ahead.low)} to ${money(ahead.high)}.` : ''), targetChart(),
      el('p', { class: 'soft' }, `Years ${plan.bought ? 'from now ' : ''}until you sell. Press the chart to change it. The shaded area is the flat's possible price.`)];
  }

  function targetChart() {
    const first = soonest(); // all years here count from now
    const last = Math.max(first + 10, plan.years - plan.held);
    const rows = Array.from({ length: last - first + 1 }, (_, i) => {
      const t = target({ ...plan, years: plan.held + first + i }, rules);
      return { years: first + i, back: t.money_back, beat: t.beat_savings, ahead: outlookAt(flat.value, first + i) };
    });
    const fan = rows.filter((r) => r.ahead);
    const node = chart('Sale price needed for each selling year, against the possible price of the flat', 320, (svg, width, height) => {
      const every = Math.ceil((last - first) / (width < 560 ? 6 : 12));
      const { x, y, box } = frame(svg, width, height, [first, last], rows.flatMap((r) => [r.back, r.beat, ...(r.ahead ? [r.ahead.low, r.ahead.high] : [])]),
        rows.filter((_, i) => i % every === 0).map((r) => [r.years, r.years]), 104);
      if (fan.length > 1) svg.append(el('path', { d: `${path([...fan.map((r) => [x(r.years), y(r.ahead.high)]), ...fan.toReversed().map((r) => [x(r.years), y(r.ahead.low)])])}Z`, fill: 'var(--up)', opacity: 0.2 }));
      const now = rows.find((r) => r.years === plan.years - plan.held);
      svg.append(el('line', { x1: x(now.years), x2: x(now.years), y1: box.top, y2: box.bottom, stroke: 'var(--ink)', 'stroke-width': 2 }),
        line(rows.map((r) => [x(r.years), y(r.back)])), line(rows.map((r) => [x(r.years), y(r.beat)]), true),
        el('circle', { cx: x(now.years), cy: y(now.back), r: 8, fill: 'var(--pick)', stroke: '#10222e', 'stroke-width': 2 }));
      const end = rows[rows.length - 1];
      endLabels(svg, x(end.years), [[y(end.back), 'Money back'], [y(end.beat), 'Beat savings']]);
      pickYear(svg, x, first, last, (n) => { if (n !== plan.years - plan.held) { plan.years = plan.held + n; form(); draw(); } });
    });
    node.classList.add('pickable');
    return node;
  }

  function drawGrid() {
    const goals = { 'Get your money back': 'money_back', 'Beat savings': 'beat_savings' };
    const rows = byYearAndRate(plan, goal, rules);
    swap(boxes.grid, segments(Object.keys(goals), Object.keys(goals).find((g) => goals[g] === goal), (g) => { goal = goals[g]; drawGrid(); }),
      table([plan.bought ? 'Years from now' : 'Years', ...rows[0].sales.map((s) => (!plan.loan_share ? 'Sell for' : s.rate === null ? 'Yours' : `${(100 * s.rate).toFixed(1)}%`))],
        rows.map((r) => [r.years === plan.held ? 'Now' : String(r.years - plan.held), ...r.sales.map((s) => money(s.sale))]), rows.map((r) => (r.years === plan.years ? 'on' : null))));
  }

  const fold = (name, ...inside) => el('details', {}, el('summary', {}, name), ...inside);
  root.replaceChildren(
    el('div', { class: 'band sun' }, el('div', { class: 'wide' }, el('h1', {}, 'What must I sell it for?'), boxes.about,
      el('div', { class: 'deal' }, boxes.answer, boxes.controls, boxes.costs))),
    el('div', { class: 'wide' }, boxes.owned, boxes.wait, el('div', { class: 'gap' },
      fold('Change the loan, fees, renovation and buyer', boxes.more),
      fold('Compare years and interest rates', boxes.grid),
      fold('Where the money goes on the day you sell', boxes.day),
      fold('What this assumes', el('ul', {}, [
        `Rules and rates checked on ${rules.checked}. The government can change them.`,
        "An ordinary resale flat, kept for at least 5 years, so there is no seller's stamp duty. Plus and Prime flats have other rules.",
        'No tax on the profit, which is usual when the flat was your home and you do not trade property.',
        'HDB loan: 2.6%, which follows the CPF rate and has not changed for over 20 years. Bank loan: 3%, a guess between about 2% now and the 4% or more of 2023.',
        'Not counted: CPF grants, the resale levy, cash paid above valuation, insurance and early repayment fees.',
        'Already own a home? A married couple with a citizen may get the 20% additional stamp duty back by selling the first home within 6 months.',
        'A guide, not financial advice. Check with HDB, IRAS or your bank before you buy.',
      ].map((x) => el('li', {}, x)))))));

  profit.setFlat = () => {
    const now = Math.min(2000000, Math.max(50000, 5000 * Math.round(flat.value.price.price / 5000)));
    if (now !== estimate && !plan.bought) [plan.price, priceSet] = [now, false]; // a new estimate fills in the price, unless it was bought long ago
    estimate = now;
    boxes.about.replaceChildren(`${sentence(flat.type)} flat, ${title(flat.place.name)}, floor ${flat.floor}. Worth about ${money(flat.value.price.price)} today. `, el('a', { href: '#price' }, 'Change flat'));
    form();
    draw();
  };
}

// ---------- the other pages ----------
function showMap(root) {
  const page = el('iframe', { src: 'map/index.html', title: 'Map of HDB price growth since 1990' });
  page.addEventListener('load', () => {
    const inside = page.contentDocument;
    const fit = () => { if (page.offsetWidth) page.style.height = `${inside.body.scrollHeight + 8}px`; };
    new ResizeObserver(fit).observe(inside.body);
    inside.documentElement.style.overflowY = 'hidden';
    fit();
  });
  root.replaceChildren(page);
}

/** How the outlook would have done in past years: the range it gave, and what happened. */
function showRecord() {
  const { price, outlook } = common.record;
  const box = el('div', { style: 'margin-top:14px' });
  const show = (name) => {
    const rows = outlook.filter((r) => `${r.years} years` === name);
    box.replaceChildren(chart(`For each start year, the range the outlook gave for ${name} later, and the real change`, 300, (svg, width, height, tip) => {
      const values = rows.flatMap((r) => [...r.forecast_pct, r.actual_pct]);
      const [low, high] = [Math.min(...values), Math.max(...values)];
      const [left, bottom] = [56, height - 28];
      const step = (width - left) / rows.length;
      const y = (v) => bottom - (v - low) / (high - low) * (bottom - 12);
      const x = (i) => left + (i + 0.5) * step;
      for (const t of ticks(low, high, 5)) svg.append(el('line', { x1: left, x2: width, y1: y(t), y2: y(t), stroke: t ? 'var(--line)' : 'var(--edge)' }), el('text', { x: left - 8, y: y(t) + 4, 'text-anchor': 'end' }, t ? percent(t / 100) : '0%'));
      rows.forEach((r, i) => {
        svg.append(el('rect', { x: x(i) - step * 0.32, width: step * 0.64, y: y(r.forecast_pct[2]), height: y(r.forecast_pct[0]) - y(r.forecast_pct[2]), fill: 'var(--up)', opacity: 0.25, rx: 3 }),
          el('circle', { cx: x(i), cy: y(r.actual_pct), r: Math.min(6, step * 0.3), fill: 'var(--ink)' }));
        if (i % Math.ceil(34 / step) === 0) svg.append(el('text', { x: x(i), y: height - 6, 'text-anchor': 'middle' }, r.start));
      });
      const point = (e) => {
        const i = Math.floor((e.clientX - svg.getBoundingClientRect().left - left) / step);
        const r = rows[i];
        if (r) tip(x(i), y(r.actual_pct), b(`${r.start} to ${r.start + r.years}`), `Really ${percent(r.actual_pct / 100)}`, `Range ${percent(r.forecast_pct[0] / 100)} to ${percent(r.forecast_pct[2] / 100)}`);
        else tip();
      };
      svg.addEventListener('pointermove', point);
      svg.addEventListener('pointerdown', point);
      svg.addEventListener('pointerleave', () => tip());
    }));
  };
  show('5 years');
  $('record').replaceChildren(
    el('h2', { class: 'gap' }, 'Would the outlook have been right before?'),
    el('p', {}, 'Bars show the range it would have given in each past year, using only what was known then. Dots show what really happened. Every dot is inside, but the ranges are wide.'),
    segments(['5 years', '10 years'], '5 years', show), box,
    el('p', { class: 'soft', style: 'margin-bottom:44px' }, `For today's price, the likely range held ${Math.round(price.range.contains_actual_pct)}% of the time in 2026. It aims for 80%.`));
}

// ---------- start ----------
const pages = ['price', 'profit', 'map', 'about'];
const OLD = { calculator: 'profit', accuracy: 'about' }; // links people may have saved
let open = '';

function route() {
  const [name, ...rest] = location.hash.slice(1).split('/');
  const page = OLD[name] ?? name;
  return [pages.includes(page) ? page : 'price', ...rest];
}

function openPage() {
  const [page, ...rest] = route();
  if (page !== open) {
    for (const p of pages) {
      $(p).hidden = p !== page;
      if (p === page) $(`tab-${p}`).setAttribute('aria-current', 'page');
      else $(`tab-${p}`).removeAttribute('aria-current');
    }
    scrollTo(0, 0);
    if (page === 'map' && !$('map').children.length) showMap($('map'));
    open = page;
  }
  if (common) chooseFrom(rest);
}

/** The flat named in the link, if it is not the one already shown. */
function chooseFrom(rest) {
  let [name, type, floor, area, lease] = [];
  try {
    [name, type, floor, area, lease] = rest.map(unpack);
  } catch { /* a broken link: show what we have */ }
  const place = name && places.find((p) => p.name === name);
  if (place && flat?.place === place && flat.type === type && flat.floor === +floor && +flat.area.toFixed(1) === +area && flat.lease === (lease ?? '')) return;
  if (place) choose(place, { type, floor: +floor, area: +area, lease });
  else if (!flat) choose(places.find((p) => p.name === START.name) ?? places.find((p) => p.kind === 'block'), START);
  else saveLink();
}

async function start() {
  try {
    common = await load('index');
  } catch {
    $('told').replaceChildren(el('p', { class: 'note' }, 'Could not load the prices. Check your connection. '), el('button', { type: 'button', onclick: start }, 'Try again'));
    return;
  }
  places = listPlaces();
  finding = finder('Search for a flat', (place) => choose(place));
  const examples = EXAMPLES.map(([name, label]) => [places.find((p) => p.name === name), label]).filter(([p]) => p);
  $('find').replaceChildren(finding.node, el('div', { class: 'try' }, el('span', {}, 'Try'), examples.map(([p, label]) => el('button', { type: 'button', onclick: () => choose(p) }, label))));
  startProfit($('profit'));
  showRecord();
  openPage();
}
addEventListener('hashchange', openPage);
openPage(); // show the right page at once, before the prices arrive
start();
