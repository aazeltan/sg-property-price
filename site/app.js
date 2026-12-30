// The page: forms, tables and charts. All sums live in sums.js, all numbers in data/.
import { byYearAndRate, ifSoldFor, outlookAt, search, soFar, target, valueOf, yearly } from './sums.js';

const $ = (id) => document.getElementById(id);
const START = { name: '684B CHOA CHU KANG CRESCENT', type: '4 ROOM' }; // shown first, so the page is never empty
const PLACE_ERROR = { street: 5, town: 9 };
const PLACE_ERROR_LEASE_KNOWN = { street: 4, town: 5 }; // average errors in %, on 300 sales from Oct to Dec 2025
const SALES_SHOWN = 300;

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
function finder(label, change, hint) {
  const id = `f${++made}`;
  const input = el('input', { id, type: 'text', role: 'combobox', autocomplete: 'off', spellcheck: 'false', 'aria-autocomplete': 'list',
    'aria-expanded': 'false', 'aria-controls': `${id}-list`, 'aria-describedby': hint ? `${id}-hint` : null, placeholder: 'Type a block, a street or a town' });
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
  return { node: el('div', {}, el('div', { class: 'find' }, el('label', { for: id }, label), input, list), hint && el('p', { class: 'soft hint', id: `${id}-hint` }, hint)), show };
}

/** Search box, flat type, floor and size. Calls change(flat), or change(null) when there is none. */
function flatForm(label, change, hint = null, anySize = false) {
  const extra = el('div', { class: 'grid flat' });
  const status = el('div', { 'aria-live': 'polite' });
  let current = 0; // ignore answers that arrive after another choice
  let last = null;
  const search_ = finder(label, (place) => choose(place), hint);

  async function choose(place, wanted = {}) {
    const turn = ++current;
    search_.show(place);
    status.replaceChildren();
    if (!place) {
      extra.replaceChildren();
      last = null;
      return change(null);
    }
    let file;
    try {
      file = await load(place.town);
    } catch {
      if (turn !== current) return undefined;
      extra.replaceChildren();
      last = null;
      status.replaceChildren(el('p', { class: 'note' }, 'Could not load the prices. Check your connection. ', el('button', { type: 'button', onclick: () => choose(place, wanted) }, 'Try again')));
      return change(null);
    }
    if (turn !== current) return undefined;
    const types = file.flats[place.name];
    const names = Object.keys(types).sort();
    setType(wanted.type in types ? wanted.type : '4 ROOM' in types ? '4 ROOM' : names[0], wanted);

    function setType(type, { floor, area, lease = '' } = {}) {
      const groups = types[type].by_lease; // streets and towns whose blocks differ in age
      const record = groups?.[lease] ?? types[type];
      const top = record.floors;
      // A listing can give a size not sold here before. The live model can price it, the stored prices cannot
      const [small, large] = [Math.min(record.sizes[0], anySize && area ? area : Infinity), Math.max(record.sizes[record.sizes.length - 1], anySize && area ? area : 0)];
      const flat = { place, type, record, file, lease: record === types[type] ? '' : lease, floor: Math.min(top, floor ?? Math.max(1, Math.floor(top / 2))), area: Math.min(large, Math.max(small, area ?? record.usual)), notes: record.notes.map((n) => file.notes[n]) };
      const sqm = (x) => `${Math.round(x)} sqm`;
      const update = () => {
        last = flat;
        change({ ...flat, value: valueOf(flat.record, flat.floor, flat.area, common) });
      };
      extra.replaceChildren(
        select('Flat type', names, type, (t) => setType(t), sentence),
        groups ? select('Years of lease left', ['', ...Object.keys(groups)], flat.lease, (x) => setType(type, { floor: flat.floor, lease: x }), leaseName)
          : el('p', { class: 'lab' }, 'Years of lease left', el('br'), place.kind === 'block' ? [b(String(Math.round(record.lease))), ' (fixed for this block)'] : b(leaseName(leaseGroup(record.bands[0].lease)))),
        top > 1 ? slider(`Floor (1 to ${top})`, { min: 1, max: top, value: flat.floor }, (x) => { flat.floor = x; update(); }) : el('p', { class: 'lab' }, 'Floor 1'),
        large - small >= 1 ? slider(`Size (${Math.round(small)} to ${Math.round(large)} sqm)`, { min: small, max: large, value: flat.area, show: sqm }, (x) => { flat.area = x; update(); })
          : el('p', { class: 'lab' }, 'Size', el('br'), b(sqm(flat.area))),
      );
      update();
    }
    return undefined;
  }
  return { node: el('div', {}, search_.node, extra, status), choose, latest: () => last };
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

/** Past sales, then the outlook opening up from today. Months count from Jan 2017. */
function timeline(value, sales) {
  const [month, year] = common.month.split(' ');
  const today = (+year - 2017) * 12 + ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'].indexOf(month);
  const fan = [{ at: today, low: value.price.low, mid: value.price.price, high: value.price.high, name: 'Today' },
    ...value.outlook.map((o) => ({ at: today + 12 * o.years, low: o.low, mid: o.mid, high: o.high, name: `In ${o.years} years` }))];
  const end = fan[fan.length - 1];
  return chart('Past sales since 2017, then the weak, middle and strong outlook for the next 10 years. The table below lists the outlook.', 340, (svg, width, height, tip) => {
    const step = width < 560 ? 5 : 2;
    const years = Array.from({ length: 21 }, (_, i) => 2017 + i).filter((v) => (v - 2020) % step === 0 && (v - 2017) * 12 <= end.at);
    const { x, y } = frame(svg, width, height, [0, end.at], [...fan.flatMap((p) => [p.low, p.high]), ...sales.map((s) => s.price)], years.map((v) => [(v - 2017) * 12, v]), 60);
    svg.append(el('path', { d: `${path([...fan.map((p) => [x(p.at), y(p.high)]), ...fan.toReversed().map((p) => [x(p.at), y(p.low)])])}Z`, fill: 'var(--up)', opacity: 0.16 }));
    svg.append(...sales.map((s) => el('circle', { cx: x(s.month), cy: y(s.price), r: 4, fill: 'var(--soft)', opacity: 0.55 })));
    svg.append(line(fan.map((p) => [x(p.at), y(p.mid)]), true), ...fan.map((p) => dot(x(p.at), y(p.mid))));
    endLabels(svg, x(end.at), [[y(end.high), 'Strong'], [y(end.mid), 'Middle'], [y(end.low), 'Weak']]);
    const targets = [
      ...sales.map((s) => [x(s.month), y(s.price), b(exact(s.price)), `Sold ${dateOf(s.month)}`, title(s.address), `Floors ${s.floor} to ${s.floor + 2}, ${Math.round(s.area)} sqm`]),
      ...fan.map((p) => [x(p.at), y(p.mid), b(p.name), `Strong ${money(p.high)}`, `Middle ${money(p.mid)}`, `Weak ${money(p.low)}`]),
    ];
    svg.addEventListener('pointermove', (e) => {
      const box = svg.getBoundingClientRect();
      const [px, py] = [e.clientX - box.left, e.clientY - box.top];
      const near = targets.map((t) => [Math.hypot(t[0] - px, t[1] - py), t]).reduce((p, q) => (q[0] < p[0] ? q : p));
      if (near[0] < 28) tip(...near[1]);
      else tip();
    });
    svg.addEventListener('pointerleave', () => tip());
  });
}
const dateOf = (month) => `${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][month % 12]} ${2017 + Math.floor(month / 12)}`;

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

/** The two target prices for every selling year, over the flat's outlook if one was chosen. */
function targetChart(plan, value) {
  const rules = common.profit;
  const first = Math.max(0, rules.min_years - plan.held); // all years here count from now
  const last = Math.max(first + 10, plan.years - plan.held);
  const rows = Array.from({ length: last - first + 1 }, (_, i) => {
    const years = first + i;
    const t = target({ ...plan, years: plan.held + years }, rules);
    return { years, back: t.money_back, beat: t.beat_savings, ahead: value && outlookAt(value, years) };
  });
  const fan = rows.filter((r) => r.ahead);
  return chart('Sale price needed for each selling year, to get your money back and to beat savings.', 320, (svg, width, height, tip) => {
    const every = Math.ceil((last - first) / (width < 560 ? 6 : 12));
    const { x, y, box } = frame(svg, width, height, [first, last], rows.flatMap((r) => [r.back, r.beat, ...(r.ahead ? [r.ahead.low, r.ahead.high] : [])]),
      rows.filter((_, i) => i % every === 0).map((r) => [r.years, r.years]), 98);
    if (fan.length) svg.append(el('path', { d: `${path([...fan.map((r) => [x(r.years), y(r.ahead.high)]), ...fan.toReversed().map((r) => [x(r.years), y(r.ahead.low)])])}Z`, fill: 'var(--soft)', opacity: 0.2 }));
    const hair = el('line', { y1: box.top, y2: box.bottom, stroke: 'var(--edge)', visibility: 'hidden' });
    svg.append(hair, line(rows.map((r) => [x(r.years), y(r.back)])), line(rows.map((r) => [x(r.years), y(r.beat)]), true));
    const now = rows.find((r) => r.years === plan.years - plan.held);
    svg.append(dot(x(now.years), y(now.back)), dot(x(now.years), y(now.beat)));
    const end = rows[rows.length - 1];
    endLabels(svg, x(end.years), [[y(end.back), 'Money back'], [y(end.beat), 'Beat savings']]);
    svg.addEventListener('pointermove', (e) => {
      const px = e.clientX - svg.getBoundingClientRect().left;
      const r = rows.reduce((p, q) => (Math.abs(x(q.years) - px) < Math.abs(x(p.years) - px) ? q : p));
      hair.setAttribute('x1', x(r.years));
      hair.setAttribute('x2', x(r.years));
      hair.setAttribute('visibility', 'visible');
      tip(x(r.years), y(r.beat), b(r.years ? `In ${plural(r.years)}` : 'Now'), `Money back ${money(r.back)}`, `Beat savings ${money(r.beat)}`,
        ...(r.ahead ? [`Likely ${money(r.ahead.low)} to ${money(r.ahead.high)}`] : []));
    });
    svg.addEventListener('pointerleave', () => { tip(); hair.setAttribute('visibility', 'hidden'); });
  });
}

// ---------- price a flat ----------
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

function showPrice(flat, ...extra) {
  const { value: v, place, type } = flat;
  const p = v.price;
  const where = place.kind === 'block' ? 'in this block' : 'here';
  const likely = ['Likely between ', b(money(p.low)), ' and ', b(money(p.high)), ` at ${common.month} prices. `];
  const about = place.kind === 'block'
    ? `${Math.round(v.lease)} years of lease left, ${flat.record.km.toFixed(1)} km from ${title(flat.record.mrt)} MRT.`
    : `This is the median of the ${v.blocks > 1 ? `${v.blocks} blocks` : '1 block'} here with this flat type and floor. ${v.leases[0] === v.leases[1] ? `They have about ${v.leases[0]} years of lease left` : `Leases left run from ${v.leases[0]} to ${v.leases[1]} years`}. `
      + `Estimates like this were off by about ${(flat.lease === '' ? PLACE_ERROR : PLACE_ERROR_LEASE_KNOWN)[place.kind]}% on average in tests, against 3 to 4% for an exact block.`
      + (flat.lease === '' && flat.record.by_lease ? ' Choosing the years of lease left makes it more accurate.' : '');
  const last = v.outlook[v.outlook.length - 1];
  const past = el('div', {}, timeline(v, []));
  const list = el('div');
  pastSales(flat).then((sales) => {
    const every = Math.ceil(sales.length / SALES_SHOWN); // a town has thousands: enough dots to see the pattern
    past.replaceChildren(timeline(v, sales.filter((_, i) => i % every === 0)), el('p', { class: 'soft' }, sales.length
      ? `Grey dots: ${type.toLowerCase()} flats sold ${where} since 2017 (up to ${SALES_SHOWN} shown). Any floor and size.` : `No past sales ${where} to show.`));
    if (sales.length) {
      const block = place.kind === 'block' ? [] : ['Block'];
      list.replaceChildren(el('details', {}, el('summary', {}, `Latest sales ${where}`), table(['Sold', ...block, 'Floors', 'Sqm', 'Price'],
        sales.slice(0, 20).map((s) => [dateOf(s.month), ...block.map(() => title(s.address)), `${s.floor} to ${s.floor + 2}`, String(+s.area.toFixed(1)), exact(s.price)]))));
    }
  }).catch(() => past.append(el('p', { class: 'soft' }, 'Past sales could not be loaded.')));

  return [
    ...flat.notes.map((n) => el('p', { class: 'note' }, n)),
    place.name === START.name && !extra.length && el('p', { class: 'note' }, b('This is an example flat. '), 'Search above to price your own.'),
    el('div', { class: 'answer' }, el('p', {}, `${sentence(type)} flat, ${title(place.name)}, floor ${flat.floor}, ${Math.round(flat.area)} sqm`), el('h2', {}, `${money(p.price)} today`), el('p', {}, likely, about), extra,
      el('button', { type: 'button', style: 'margin-top:8px', onclick: () => { calculatorForm.choose(place, flat); location.hash = 'calculator'; } }, 'What should I sell it for later?')),
    el('h3', {}, 'Why this price'),
    el('p', {}, `Starting from the average flat sold (${money(v.average)}), these push the price up or down.`),
    reasonBars(v.reasons),
    el('h3', {}, 'What it might be worth later'),
    el('p', {}, 'Trust the shaded range more than the middle line. Nobody can predict the market 5 or 10 years out.'),
    past,
    table(['', 'Weak', 'Middle', 'Strong'], v.outlook.flatMap((o) => [
      [`In ${o.years} years`, money(o.low), money(o.mid), money(o.high)], ["in today's money", money(o.real.low), money(o.real.mid), money(o.real.high)]])),
    v.outlook.map((o) => el('p', {}, b(`${o.years} year middle: `), `inflation ${signed(o.effects.inflation)}, market growing faster than inflation ${signed(o.effects.market)}, `
      + `lease down to ${Math.round(o.leaseThen)} years ${signed(o.effects.ageing)}.`)),
    el('h3', {}, 'What if policies change?'),
    el('p', {}, 'These are not forecasts. Each one asks: what if the next 5 years go like a past period, then growth returns to the main outlook?'),
    table(['', ...v.outlook.map((o) => `In ${o.years} years`), `In ${last.years} years, today's money`], [
      ['Main outlook, middle', ...v.outlook.map((o) => money(o.mid)), money(last.real.mid)],
      ...v.whatIf.map((s) => [`${s.name} (${s.period})`, ...s.prices.map((x) => money(x.price)), money(s.prices[s.prices.length - 1].real)])]),
    el('details', {}, el('summary', {}, 'What happened in those periods'),
      v.whatIf.map((s) => el('p', {}, b(`${s.name}, ${s.period}: `), `${s.story} Prices ${s.past_real_growth_pct >= 0 ? 'rose' : 'fell'} ${Math.abs(s.past_real_growth_pct)}% after inflation.`)),
      el('p', { class: 'soft' }, 'Policies were never the only cause, so this shows what the market did, not what a policy did.')),
    plusRules(last),
    list,
  ].flat().filter(Boolean);
}

let plusCut = 10;
let plusOpen = false;
function plusRules(last) {
  const answer = el('p');
  const show = () => answer.replaceChildren(`In ${last.years} years, the middle outlook would be `, b(money(last.mid * (1 - plusCut / 100))), ` instead of ${money(last.mid)}.`);
  show();
  return el('details', { open: plusOpen, ontoggle: (e) => { plusOpen = e.target.open; } }, el('summary', {}, 'Suppose this flat had Plus or Prime rules'),
    el('div', { style: 'max-width:340px' }, slider('Price discount you expect', { min: 0, max: 40, value: plusCut, show: (x) => `${x}%` }, (x) => { plusCut = x; show(); })), answer,
    el('p', { class: 'soft' }, 'The discount is your guess. No Plus or Prime flat has reached the end of its 10-year minimum stay, so there are no resales to measure. '
      + 'The rules: fewer buyers qualify because of an income limit, the whole flat cannot be rented out, and the first owner pays HDB back part of the sale price.'));
}

// ---------- paste a listing ----------
const LIVE = 'api/live'; // the only part of this site that needs a server

async function askLive(body) {
  const reply = await fetch(LIVE, body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!reply.ok) throw new Error(`live: ${reply.status}`);
  return reply.json();
}

function listingTab(root) {
  const box = el('textarea', { id: 'listing-text', maxlength: 6000, placeholder: 'For example: 4rm at 684B CCK Crescent, 7th floor, 90 sqm, newly renovated, asking $520k' });
  const read = el('button', { type: 'button', class: 'main', onclick: () => readText() }, 'Read it');
  const reader = el('p', { class: 'soft', style: 'margin-top:10px' });
  const [status, questions, body, result] = [el('div', { 'aria-live': 'polite' }), el('div'), el('div', { hidden: true }), el('div')];
  let found = null;
  let draft = null;
  let reading = 0;
  let turn = 0; // ignore live prices for a flat that has since changed
  let waiting = 0;

  const form = flatForm('Block, street or town', (flat) => {
    clearTimeout(waiting);
    const mine = ++turn;
    if (!flat) return result.replaceChildren();
    const named = found?.draft.address; // a different block than the text names is another flat: its asking price does not apply
    questions.hidden = Boolean(named) && named !== flat.place.name;
    if (found && !named && draft.address !== flat.place.name) recheck(flat.place);
    // The stored price shows at once, for the nearest size we have. Then the model prices this exact flat
    const { sizes } = flat.record;
    const stored = { ...flat, area: Math.min(sizes[sizes.length - 1], Math.max(sizes[0], flat.area)) };
    show(stored, 'Checking with the live model…');
    waiting = setTimeout(async () => {
      try {
        const live = await askLive({ address: flat.place.name, flat_type: flat.type, floor: flat.floor, area_sqm: flat.area, lease_from: flat.lease === '' ? null : +flat.lease });
        if (mine === turn) show({ ...flat, notes: live.warnings, value: valueOf(flat.record, flat.floor, flat.area, common, live) }, 'Priced live by the model.');
      } catch {
        if (mine === turn) show(stored, `The live model did not answer, so this is our stored price for ${Math.round(stored.area)} sqm.`);
      }
    }, 300);
    return undefined;
  }, null, true);

  const show = (flat, how) => result.replaceChildren(...showPrice(flat, asking(flat), el('p', { class: 'soft' }, how)));

  function asking(flat) {
    if (!draft || draft.address !== flat.place.name) return [];
    const { price, low, high } = flat.value.price;
    const ask = draft.asking_price;
    const gap = 100 * (ask / price - 1);
    const where = ask > high ? 'above the likely range' : ask < low ? 'below the likely range' : 'inside the likely range';
    return [
      ask ? el('p', {}, b(`Asking ${money(ask)}: `), `${Math.abs(gap).toFixed(0)}% ${gap >= 0 ? 'above' : 'below'} the estimate, ${where}.`) : null,
      draft.highlights.length ? el('p', { class: 'soft' }, `The text also mentions: ${draft.highlights.join(', ')}. The estimate cannot see this.`) : null,
    ];
  }

  function showQuestions() {
    questions.replaceChildren(draft.questions.length
      ? el('div', { class: 'note' }, b('Please check'), el('ul', {}, draft.questions.map((q) => el('li', {}, q))))
      : el('p', { class: 'note' }, 'Everything needed was in the text. Check it below.'),
    el('div', { class: 'near' }, draft.similar_addresses.map((a) => el('button', { type: 'button', onclick: () => choose(a) }, title(a)))));
  }

  const choose = (address) => {
    const place = places.find((p) => p.name === address);
    if (place) recheck(place, true);
  };

  /** The person picked the block, so ask again what is missing. */
  async function recheck(place, fill = false) {
    const mine = reading;
    if (place.kind !== 'block') {
      draft = { ...draft, address: place.name, questions: [], similar_addresses: [] };
      questions.replaceChildren();
    } else {
      try {
        const next = await askLive({ listing: found.listing, address: place.name });
        if (mine !== reading) return;
        draft = next;
        showQuestions();
      } catch {
        if (mine !== reading) return;
        draft = { ...draft, address: place.name, similar_addresses: [] };
      }
    }
    if (fill || place.kind === 'block') fillIn(place);
  }

  const fillIn = (place) => form.choose(place, { type: draft.flat_type, floor: draft.floor ?? undefined, area: draft.area_sqm ?? undefined });

  async function readText() {
    const text = box.value.trim();
    if (!text) return box.focus();
    const mine = ++reading;
    read.disabled = true;
    status.replaceChildren(el('p', { class: 'soft', style: 'margin-top:14px' }, 'Reading… the first one can take a few seconds while the model starts.'));
    try {
      found = await askLive({ text });
      draft = found.draft;
      status.replaceChildren();
      body.hidden = false;
      questions.hidden = false;
      showQuestions();
      const place = places.find((p) => p.name === draft.address);
      if (place) fillIn(place);
      else form.choose(null);
    } catch {
      status.replaceChildren(el('p', { class: 'note' }, 'Could not read the listing just now. Please try again in a moment, or use Price a flat.'));
    }
    if (mine === reading) read.disabled = false;
    return undefined;
  }

  root.replaceChildren(el('label', { for: 'listing-text' }, 'Paste a listing, or describe a flat'), box, read, reader, status, questions, body);
  body.append(form.node, result);
  // Wake the model now, so it is ready by the time the text is pasted
  askLive().then((x) => reader.replaceChildren(x.reader === 'claude'
    ? 'The text is sent to Claude, an AI model by Anthropic, to be read. Phone numbers and emails are removed first.'
    : 'Read by matching text patterns, not AI, so tidy listings work best. Your text is not saved.')).catch(() => {});
}

// ---------- profit calculator ----------
let calculatorForm;

function calculator(root) {
  const rules = common.profit;
  const plan = {
    price: 600000, years: 10, bought: null, held: 0, loan: 'HDB loan', loan_share: rules.max_loan, loan_years: 25, buyer: Object.keys(rules.buyers)[0], buying_agent: 0.01, selling_agent: 0.02,
    renovation: 0, monthly_costs: 0, monthly_rent_saved: 0, savings_rate: rules.cpf_rate, profit: 0, cpf_share: 1,
  };
  let value = null;
  let goal = 'money_back';
  const [estimate, answer, main, more, result] = [el('div'), el('div', { class: 'answer stay', 'aria-live': 'polite' }), el('div', { class: 'grid' }), el('div', { class: 'grid four' }), el('div')];
  const useLoan = (loan) => {
    const { first_rate, later_rate, buying_fees, selling_fees } = rules.loans[loan];
    // One slider for the whole loan, so both rates start from the later one. For a past purchase, one for so far and one for now on
    const past = plan.bought ? first_rate : later_rate;
    Object.assign(plan, { loan, first_rate: past, later_rate: past, rate_ahead: later_rate, buying_fees, selling_fees, loan_share: loan === 'No loan' ? 0 : rules.max_loan, loan_years: 25 });
  };
  useLoan(plan.loan);
  const set = (key, scale = 1) => (x) => { plan[key] = x / scale; draw(); };

  const NOT_YET = 'Not yet';
  const slideHint = el('span', {}, ' Slide the price if yours is different.');
  const thisYear = new Date().getFullYear();
  let priceSet = false;
  const soonest = () => Math.max(0, rules.min_years - plan.held);
  function setBought(answer_) {
    plan.bought = answer_ === NOT_YET ? null : +answer_;
    plan.held = plan.bought ? thisYear - plan.bought : 0;
    plan.years = plan.bought ? plan.held + soonest() : 10;
    useLoan(plan.loan);
    slideHint.hidden = Boolean(plan.bought);
    form();
    draw();
  }

  function form() {
    const none = plan.loan === 'No loan';
    const past = Boolean(plan.bought);
    const rate = (label, value_, change) => slider(label, { min: 0, max: 6, step: 0.1, value: +(value_ * 100).toFixed(1), show: (x) => `${x.toFixed(1)}%`, disabled: none }, (x) => { change(x / 100); draw(); });
    const pct = (x) => `${x}%`;
    main.replaceChildren(...[
      select('When did you buy it?', [NOT_YET, ...Array.from({ length: thisYear - rules.first_year + 1 }, (_, i) => String(thisYear - i))], String(plan.bought ?? NOT_YET), setBought),
      slider(past ? 'Price you paid' : 'Price you buy for', { min: 50000, max: 2000000, step: 5000, value: plan.price, show: exact }, (x) => { plan.price = x; priceSet = true; draw(); }),
      slider(past ? 'Years from now until you sell' : 'Years until you sell', { min: soonest(), max: 30, value: plan.years - plan.held }, (x) => { plan.years = plan.held + x; draw(); }),
      past ? rate('Average loan rate so far', plan.later_rate, (x) => { plan.first_rate = plan.later_rate = x; })
        : rate('Loan interest rate', plan.later_rate, (x) => { plan.first_rate = plan.later_rate = plan.rate_ahead = x; }),
      past ? rate('Loan rate from now on', plan.rate_ahead, (x) => { plan.rate_ahead = x; }) : null,
      slider('Loan, share of the price', { min: 0, max: Math.round(100 * (past ? rules.max_loan_before : rules.max_loan)), step: 5, value: Math.round(plan.loan_share * 100), show: pct, disabled: none }, set('loan_share', 100)),
      slider('Renovation', { min: 0, max: 200000, step: 5000, value: plan.renovation, show: exact }, set('renovation')),
      slider('Profit you want', { min: 0, max: 500000, step: 10000, value: plan.profit, show: exact }, set('profit')),
      slider('Rent you save a month', { min: 0, max: 6000, step: 100, value: plan.monthly_rent_saved, show: exact }, set('monthly_rent_saved')),
      select('How you pay', Object.keys(rules.loans), plan.loan, (loan) => { useLoan(loan); form(); draw(); }),
      select('Who is buying', Object.keys(rules.buyers), plan.buyer, (x) => { plan.buyer = x; draw(); }),
    ].filter(Boolean));
    more.replaceChildren(
      number('Your agent when buying (%)', 100 * plan.buying_agent, 5, set('buying_agent', 100)),
      number('Your agent when selling (%)', 100 * plan.selling_agent, 5, set('selling_agent', 100)),
      number('Legal and admin, buying ($)', plan.buying_fees, 100000, set('buying_fees')),
      number('Legal and admin, selling ($)', plan.selling_fees, 100000, set('selling_fees')),
      select('Loan length (years)', Array.from({ length: plan.loan === 'Bank loan' || past ? 26 : 21 }, (_, i) => String(i + 5)), String(plan.loan_years), (x) => { plan.loan_years = +x; draw(); }),
      number('Running costs a month ($)', plan.monthly_costs, 20000, set('monthly_costs')),
      number('Savings would earn (%)', 100 * plan.savings_rate, 15, set('savings_rate', 100)),
      number('Paid from CPF (%)', 100 * plan.cpf_share, 100, set('cpf_share', 100)),
    );
  }

  /** 'after 10 years', or for a flat already bought 'if you sell in 2 years, 12 years after buying'. */
  function when() {
    if (!plan.bought) return `after ${plural(plan.years)}`;
    const ahead = plan.years - plan.held;
    return `if you sell ${ahead ? `in ${plural(ahead)}` : 'now'}, ${plural(plan.years)} after buying`;
  }

  /** What a past purchase has cost up to today. */
  function costsSoFar() {
    const s = soFar(plan, rules);
    const today = value && plan.held >= rules.min_years && ifSoldFor({ ...plan, years: plan.held }, value.price.price, rules);
    return [
      !priceSet && el('p', { class: 'note' }, b('Check the price. '), `It is still at our starting figure of ${exact(plan.price)}. Slide it to what you paid in ${plan.bought}.`),
      el('h3', {}, 'Your costs so far'),
      el('p', {}, `Estimated from ${plan.bought} to ${thisYear}, on top of the ${exact(plan.price)} price.`),
      table(null, [...Object.entries(s.costs).map(([k, x]) => [k, exact(x)]), ['Total so far', exact(s.total)]], [...Array(Object.keys(s.costs).length), 'total']),
      plan.loan_share ? el('p', {}, b('Your loan: '), `about ${money(s.loan_repaid)} repaid and ${money(s.loan_left)} still owed`, s.instalment_now ? `, at ${exact(s.instalment_now)} a month from now on.` : '.') : null,
      s.cpf_refund ? el('p', {}, b('CPF to put back when you sell: '), `about ${money(s.cpf_refund)}, including the 2.5% interest it would have earned. It is still your money.`) : null,
      today && el('p', {}, b(`If you sold today at the estimated ${money(value.price.price)}: `), `${today.profit >= 0 ? 'a profit' : 'a loss'} of ${money(Math.abs(today.profit))} after all costs, or ${signed(today.against_savings)} compared with savings.`),
      el('p', { class: 'soft' }, `Uses the stamp duty and GST rules of ${plan.bought}, as they stood in July. Fees and interest are estimates: enter your own under “Fees and other details”.`),
    ];
  }

  let waiting = 0;
  function draw() {
    const t = target(plan, rules);
    answer.replaceChildren(el('h2', {}, `Sell for ${money(t.money_back)}`),
      el('p', {}, `to ${plan.profit ? `make ${money(plan.profit)}` : 'get your money back'} ${when()}. That is `, b(percent(t.money_back / plan.price - 1)),
        ` from the price you paid, or ${percent(yearly(t.money_back, plan), 1)} a year.`),
      el('p', {}, `To also beat ${(100 * plan.savings_rate).toFixed(1)}% a year in savings, sell for `, b(money(t.beat_savings)), '.'));
    cancelAnimationFrame(waiting); // the rest is heavier, so draw it once per frame while a slider moves
    waiting = requestAnimationFrame(() => result.replaceChildren(...details(t)));
  }

  function details(t) {
    const grid = el('div', { class: 'tight' });
    const goals = { 'Get your money back': 'money_back', 'Beat savings': 'beat_savings' };
    const drawGrid = () => {
      const rows = byYearAndRate(plan, goal, rules);
      grid.replaceChildren(table([plan.bought ? 'Years from now' : 'Years', ...rows[0].sales.map((s) => (!plan.loan_share ? 'Sell for' : s.rate === null ? 'Your rate' : `${(100 * s.rate).toFixed(1)}%`))],
        rows.map((r) => [r.years === plan.held ? 'Now' : String(r.years - plan.held), ...r.sales.map((s) => [money(s.sale), el('small', {}, percent(s.rise))])]), rows.map((r) => (r.years === plan.years ? 'on' : null))));
    };
    drawGrid();
    const sold = ifSoldFor(plan, t.money_back, rules);
    const ahead = value && outlookAt(value, plan.years - plan.held);
    const cases = ahead && ['low', 'mid', 'high'].map((k) => ifSoldFor(plan, ahead[k], rules));
    return [
      ...(plan.bought ? costsSoFar() : []),
      !plan.monthly_rent_saved && el('p', { class: 'soft' }, 'Rent is not counted. If you would be renting otherwise, move the rent slider: it can lower the price a lot.'),
      el('h3', {}, plan.loan_share ? 'What to sell for, by year and interest rate' : 'What to sell for, by year'),
      segments(Object.keys(goals), Object.keys(goals).find((g) => goals[g] === goal), (g) => { goal = goals[g]; drawGrid(); }),
      grid,
      el('p', { class: 'soft' }, `Below each price: the change from what you paid.${plan.loan_share ? ` Your rate${plan.bought ? ' from now on' : ''} is ${(100 * plan.rate_ahead).toFixed(1)}%.` : ''}`),
      ...(cases ? [
        el('h3', {}, 'Is that likely for this flat?'),
        table(['', 'Weak', 'Middle', 'Strong'], [['Sells for', ...cases.map((s) => money(s.sale))], ['Profit after all costs', ...cases.map((s) => signed(s.profit))],
          ['Compared with savings', ...cases.map((s) => signed(s.against_savings))]]),
        el('p', { class: 'soft' }, "Weak, middle and strong come from this flat's outlook. The middle often misses, so plan for the weak case too."),
      ] : value ? [el('p', { class: 'note' }, 'The outlook stops at 10 years, so there is nothing to compare this with. Try 10 years or fewer.')] : []),
      el('h3', {}, 'If you wait longer'),
      targetChart(plan, value),
      el('p', { class: 'soft' }, `Years ${plan.bought ? 'from now ' : ''}until you sell.${value ? " Grey: the flat's likely range from the outlook, up to 10 years." : ''}`),
      el('h3', {}, 'Where the money goes'),
      table(null, [['Price you paid', exact(plan.price)], ...Object.entries(t.costs).map(([k, x]) => [k, exact(x)]), ...(plan.profit ? [['Profit you want', exact(plan.profit)]] : []),
        [plan.profit ? 'Sale price to make that profit' : 'Sale price to get your money back', exact(t.money_back)]], [...Array(Object.keys(t.costs).length + 1 + (plan.profit ? 1 : 0)), 'total']),
      plan.loan_share && !plan.bought ? el('p', {}, b('Monthly instalment: '), `${exact(t.first_instalment)}.`) : null,
      el('p', {}, b(`On the day you sell for ${money(t.money_back)}: `), `${money(sold.loan_left)} repays the loan, ${money(sold.to_cpf)} goes back to your CPF account and `
        + `${sold.cash >= 0 ? `${money(sold.cash)} is left in cash` : `you top up ${money(-sold.cash)} in cash for the selling costs`}. The CPF part is still your money.`),
      assumptions,
    ].filter(Boolean);
  }
  const assumptions = el('details', {}, el('summary', {}, 'What this assumes'), el('ul', {}, [
    `Rules and rates checked on ${rules.checked}. The government can change them.`,
    'An ordinary resale flat. Plus and Prime flats have a 10-year minimum stay and other rules.',
    "No seller's stamp duty: it ends after 4 years, and you cannot sell before 5.",
    'No tax on the profit, which is usual when the flat was your home and you do not trade property.',
    'HDB loan: 2.6%, which follows the CPF rate and has not changed for over 20 years. Bank loan: 3%, a guess between about 2% now and the 4% or more of 2023. Slide it to test.',
    'Not counted: CPF grants, the resale levy, cash paid above valuation, insurance and early repayment fees.',
    'Already own a home? A married couple with a citizen may get the 20% back by selling the first home within 6 months.',
    'A guide, not financial advice. Check with HDB, IRAS or your bank before you buy.',
  ].map((x) => el('li', {}, x))));

  let shown = null;
  calculatorForm = flatForm('Block, street or town (optional)', (flat) => {
    value = flat?.value ?? null;
    estimate.replaceChildren();
    if (flat) {
      const price = Math.min(2000000, Math.max(50000, 5000 * Math.round(value.price.price / 5000)));
      if (price !== shown && !plan.bought) [plan.price, priceSet] = [price, false]; // a new estimate fills in the price, unless it was bought long ago
      shown = price;
      estimate.replaceChildren(el('p', { class: 'soft' }, `Estimated at ${money(value.price.price)} today.`, slideHint), ...flat.notes.map((n) => el('p', { class: 'note' }, n)));
    } else shown = null;
    form();
    draw();
  });
  root.replaceChildren(calculatorForm.node, estimate, answer, main, el('details', {}, el('summary', {}, 'Fees and other details'), more), result);
  form();
  draw();
}

// ---------- the other tabs ----------
function mapTab(root) {
  const frame_ = el('iframe', { src: 'map/index.html', title: 'Map of HDB price growth since 1990' });
  frame_.addEventListener('load', () => {
    const page = frame_.contentDocument.documentElement;
    const fit = () => { if (frame_.offsetWidth) frame_.style.height = `${frame_.contentDocument.body.scrollHeight + 8}px`; };
    new ResizeObserver(fit).observe(frame_.contentDocument.body);
    page.style.overflowY = 'hidden';
    frame_.contentDocument.querySelector('main').style.padding = '0'; // this page already has margins
    fit();
  });
  root.replaceChildren(frame_);
}

function accuracyTab(root) {
  const { price, outlook } = common.record;
  const [first, last] = price.period.map((m) => new Date(`${m.slice(0, 7)}-15`).toLocaleDateString('en', { month: 'short', year: 'numeric' }));
  const names = { model: 'This model', recent_sales: 'Recent sales in the same block', linear: 'Simple linear model' };
  const years = el('div');
  const show = (ahead) => years.replaceChildren(table(['From', 'To', 'Weak', 'Middle', 'Strong', 'What happened'], outlook.filter((r) => `${r.years} years` === ahead)
    .map((r) => [String(r.start), String(r.start + r.years), ...r.forecast_pct.map((x) => percent(x / 100)), b(percent(r.actual_pct / 100))])));
  show('5 years');
  root.replaceChildren(
    el('h3', { style: 'margin-top:0' }, "Today's price"),
    el('p', {}, `Tested on ${price.sales.toLocaleString('en')} sales from ${first} to ${last}, each priced using only earlier sales.`),
    table(['Method', 'Average error', 'In dollars', 'Within 10%'], Object.entries(names).map(([k, name]) => [name, `${price[k].mape.toFixed(2)}%`, exact(price[k].mae), `${Math.round(price[k].within_10pct)}%`]), ['on']),
    el('p', {}, `The likely range contained the real price ${Math.round(price.range.contains_actual_pct)}% of the time. It aims for 80%.`),
    el('h3', {}, '5 and 10 year outlook'),
    el('p', {}, 'What it would have said in past years, using only what was known then. The range has held so far. The middle often misses, because it cannot see slumps and booms coming.'),
    segments(['5 years', '10 years'], '5 years', show), years,
    el('h3', {}, 'What it cannot see'),
    el('p', {}, 'Renovation, view, facing, the exact floor (HDB only publishes bands of 3) and how urgent the sale is. Future rule changes are not in the outlook.'),
    el('h3', {}, 'Why this page is instant'),
    el('p', {}, 'Every price was worked out in advance and stored, so there is no server to wake up. Only pasted listings are priced live. Sizes in between the stored ones are filled in, '
      + 'which changed the price by 0.04% on average for flats sold in 2026, and by about 1% at sizes that rarely sell.'),
  );
}

// ---------- start ----------
const drawn = new Set();
const tabs = ['home', 'price', 'calculator', 'listing', 'map', 'accuracy'];
function openTab() {
  const name = tabs.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'home';
  for (const t of tabs) {
    $(t).hidden = t !== name;
    $(`tab-${t}`).setAttribute('aria-selected', String(t === name));
  }
  scrollTo(0, 0);
  if (!drawn.has(name) && (common || !['accuracy', 'listing'].includes(name))) { // these need the prices first
    drawn.add(name);
    ({ map: mapTab, accuracy: accuracyTab, listing: listingTab }[name] ?? (() => {}))($(name));
  }
}

async function start() {
  try {
    common = await load('index');
  } catch {
    for (const t of ['price', 'calculator', 'listing', 'accuracy']) {
      $(t).replaceChildren(el('p', { class: 'note' }, 'Could not load the prices. Check your connection. ', el('button', { type: 'button', onclick: start }, 'Try again')));
    }
    return;
  }
  places = listPlaces();
  const result = el('div');
  const form = flatForm('Search for your flat', (flat) => result.replaceChildren(...(flat ? showPrice(flat)
    : [el('p', {}, "Choose a block to see today's price, the reasons behind it, and a 5 and 10 year outlook. Not sure of the block? Pick a street or a whole town.")])),
  'Type a block (684B Choa Chu Kang Crescent), a street (Ang Mo Kio Avenue 3) or a town (Toa Payoh). Short forms work too, like “684b cck cres”.');
  $('price').replaceChildren(form.node, result);
  calculator($('calculator'));
  if (['#accuracy', '#listing'].includes(location.hash)) openTab();
  form.choose(places.find((p) => p.name === START.name) ?? places.find((p) => p.kind === 'block'), START);
}
addEventListener('hashchange', openTab);
openTab(); // the home page needs no data, so show it at once
start();
