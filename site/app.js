// The page: dropdowns, answers and tables. All sums live in sums.js, all numbers in data/.
import { byYearAndRate, ifSoldFor, outlookAt, soFar, target, valueOf, yearly } from './sums.js';

const $ = (id) => document.getElementById(id);
const START = { name: '684B CHOA CHU KANG CRESCENT', type: '4 ROOM' }; // shown first, so the page is never empty
const PLACE_ERROR = { street: 5, town: 9 };
const PLACE_ERROR_LEASE_KNOWN = { street: 4, town: 5 }; // average errors in %, on 300 sales from Oct to Dec 2025
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
// The model's reasons, grouped so the list stays short. Any name not listed here goes under "Everything else"
const GROUPS = { Location: 'Location and MRT', 'Distance to MRT': 'Location and MRT', 'Size and flat type': 'Size and flat type', 'Remaining lease': 'Lease left', 'Floor level': 'Floor' };

/** Make an element. Text always goes in as text, never as HTML. */
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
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

/** Every place that can be priced: whole towns, streets (any block) and single blocks. */
function listPlaces() {
  const out = new Map();
  const put = (name, kind, file, town, road = '', block = '') => out.set(name, { name, kind, file, town, road, block });
  for (const [town, file] of common.towns) put(`${town} (WHOLE TOWN)`, 'town', file, town);
  for (const [road, at, sold, blocks] of common.streets) {
    const [town, file] = common.towns[at];
    if (sold) put(`${road} (ANY BLOCK)`, 'street', file, town, road);
    for (const block of blocks) put(`${block} ${road}`, 'block', file, town, road, block);
  }
  return out;
}

// ---------- form parts ----------
let made = 0;
function slider(label, { min, max, step = 1, value, show = String, disabled = false }, change) {
  const id = `s${++made}`;
  const out = el('output', { for: id }, show(value));
  const input = el('input', { type: 'range', id, name: label, min, max, step, disabled, 'aria-valuetext': show(value) });
  input.value = value;
  input.addEventListener('input', () => {
    out.textContent = show(+input.value);
    input.setAttribute('aria-valuetext', show(+input.value));
    change(+input.value);
  });
  return el('div', { class: 'slider' }, el('div', { class: 'top' }, el('label', { for: id }, label), out), input);
}

function select(label, options, value, change, show = String, disabled = false) {
  const box = el('select', { name: label, disabled, onchange: () => change(box.value) }, options.map((o) => el('option', { value: o, selected: o === value }, show(o))));
  return el('label', {}, label, box);
}

function number(label, value, max, change, disabled = false, step = 'any') {
  const box = el('input', { type: 'number', name: label, inputmode: 'decimal', min: 0, max, step, value, disabled });
  box.addEventListener('input', () => {
    if (box.value !== '' && box.validity.valid) change(+box.value);
  });
  return el('label', {}, label, box);
}

/** Replace what is in a box without losing the keyboard's place. */
function swap(box, ...nodes) {
  const held = box.contains(document.activeElement) && document.activeElement.name;
  box.replaceChildren(...nodes);
  if (held) box.querySelector(`[name="${CSS.escape(held)}"]`)?.focus({ preventScroll: true });
}

const pair = (...nodes) => el('div', { class: 'half' }, nodes.filter(Boolean));
const fold = (name, ...inside) => el('details', {}, el('summary', {}, name), ...inside);
const leaseGroup = (years) => String(Math.floor(years / 10) * 10);
const leaseName = (group) => (group === '' ? 'Any' : `${group} to ${+group + 9}`);
const inOrder = (text) => text.replace(/\d+/g, (n) => n.padStart(4, '0')); // so block 9 comes before 10

// ---------- the flat, shared by the Price and Profit pages ----------
let flat = null; // { place, type, record, file, lease, floor, area, notes, value }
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
  let file;
  try {
    file = await load(place.file);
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
  showChoices(all, groups);
  update();
}

function showChoices(all, groups) {
  const { place, file, type, record } = flat;
  const go = (name) => choose(places.get(name), { type, floor: flat.floor, area: flat.area });
  const roads = common.streets.filter(([, at]) => common.towns[at][0] === place.town);
  const [, , sold, blocks] = roads.find(([road]) => road === place.road) ?? [];
  const pickRoad = (road) => {
    const [, , any, inside] = roads.find(([name]) => name === road) ?? [];
    go(!road ? `${place.town} (WHOLE TOWN)` : any ? `${road} (ANY BLOCK)` : `${inside[0]} ${road}`);
  };
  const [small, large] = [record.sizes[0], record.sizes[record.sizes.length - 1]];
  const whole = Array.from({ length: Math.floor(large) - Math.ceil(small) + 1 }, (_, i) => Math.ceil(small) + i);
  const sizes = [...new Set([small, ...whole, record.usual, flat.area, large])].sort((p, q) => p - q).map(String);
  swap($('choices'), ...[
    select('Town', common.towns.map(([town]) => town), place.town, (town) => go(`${town} (WHOLE TOWN)`), title),
    select('Street', ['', ...roads.map(([road]) => road).sort()], place.road, pickRoad, (x) => (x ? title(x) : 'Any street')),
    pair(
      select('Block', blocks ? [...(sold ? [''] : []), ...[...blocks].sort((p, q) => (inOrder(p) < inOrder(q) ? -1 : 1))] : [''], place.block, (x) => go(x ? `${x} ${place.road}` : `${place.road} (ANY BLOCK)`), (x) => x || 'Any block', !blocks),
      select('Floor', Array.from({ length: record.floors }, (_, i) => String(i + 1)), String(flat.floor), (x) => { flat.floor = +x; update(); })),
    pair(
      select('Flat type', Object.keys(all).sort(), type, (x) => setType(place, file, x, { floor: flat.floor }), sentence),
      select('Size', sizes, String(flat.area), (x) => { flat.area = +x; update(); }, (x) => `${+(+x).toFixed(1)} sqm`)),
    groups && select('Years of lease left', ['', ...Object.keys(groups)], flat.lease, (x) => setType(place, file, type, { floor: flat.floor, lease: x }), leaseName),
  ].filter(Boolean));
}

function update() {
  flat.value = valueOf(flat.record, flat.floor, flat.area, common);
  showPrice();
  saveLink();
  profit.setFlat();
}

// ---------- price ----------
/** Sales since 2017 of this flat type in the block, street or town, latest first. */
async function pastSales(flat) {
  const all = await load(`${flat.place.file}-sales`);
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
    ? `${Math.round(v.lease)} years of lease left. ${record.km.toFixed(1)} km from ${title(record.mrt)} MRT.`
    : `Median of ${v.blocks} block${v.blocks === 1 ? '' : 's'}. Without the exact block, expect to be about ${(flat.lease === '' ? PLACE_ERROR : PLACE_ERROR_LEASE_KNOWN)[place.kind]}% off.`;
  const why = new Map([...new Set(Object.values(GROUPS)), 'Everything else'].map((name) => [name, 0]));
  for (const [name, x] of v.reasons) {
    const group = GROUPS[name] ?? 'Everything else';
    why.set(group, why.get(group) + x);
  }
  $('told').replaceChildren(
    el('p', { class: 'small' }, 'Price today'),
    el('p', { class: 'big' }, money(v.price.price)),
    el('p', {}, `Likely between ${money(v.price.low)} and ${money(v.price.high)}.`),
    el('p', { class: 'soft' }, facts),
    ...flat.notes.map((n) => el('p', { class: 'note' }, n)));
  const later = [5, 10].map((years) => [years, outlookAt(v, years)]);
  const sold = fold(`Latest sales ${place.kind === 'block' ? 'in this block' : 'here'}`, el('p', { class: 'soft' }, 'Loading…'));
  sold.open = $('more').querySelector('details')?.open ?? false;
  sold.addEventListener('toggle', () => { if (sold.open) showSales(sold); });
  if (sold.open) showSales(sold);
  $('more').replaceChildren(
    el('h2', {}, 'Why'),
    table(null, [['Average flat', money(v.average)], ...[...why].map(([name, x]) => [name, signed(x)]), ['This flat', money(v.price.price)]], [...Array(why.size + 1).fill(null), 'total']),
    el('h2', {}, 'Later'),
    table(['', 'Middle case', 'Weak to strong'], later.map(([years, p]) => [`In ${years} years`, money(p.mid), `${money(p.low)} to ${money(p.high)}`]), ['range', 'range']),
    el('p', { class: 'soft' }, 'Nobody can predict the market, so trust the range more than the middle.'),
    sold);
}

async function showSales(box) {
  const chosen = flat;
  let inside;
  try {
    const sales = await pastSales(chosen);
    const block = chosen.place.kind === 'block' ? [] : ['Block'];
    inside = sales.length ? table(['Sold', ...block, 'Floors', 'Sqm', 'Price'],
      sales.slice(0, 12).map((s) => [dateOf(s.month), ...block.map(() => title(s.address)), `${s.floor} to ${s.floor + 2}`, String(+s.area.toFixed(1)), exact(s.price)]))
      : el('p', { class: 'soft' }, 'None since 2017.');
  } catch {
    inside = el('p', { class: 'soft' }, 'Could not load the sales. Close this and open it to try again.');
  }
  box.replaceChildren(box.firstChild, inside);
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
  const boxes = { about: el('p', { class: 'soft' }), answer: el('div', { class: 'told', 'aria-live': 'polite' }), controls: el('div', { class: 'fields' }), more: el('div', { class: 'fields' }), rest: el('div'), grid: el('div'), day: el('p') };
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
    swap(boxes.controls,
      select('When did you buy it?', ['', ...Array.from({ length: thisYear - rules.first_year }, (_, i) => String(thisYear - 1 - i))], String(plan.bought ?? ''), (x) => setBought(x ? +x : null), (x) => x || 'Not yet'),
      slider(own ? 'Price you paid' : 'Price you pay', { min: 50000, max: 2000000, step: 5000, value: plan.price, show: exact }, (x) => { plan.price = x; priceSet = true; draw(); }),
      slider(own ? 'Years from now until you sell' : 'Years until you sell', { min: soonest(), max: 30, value: plan.years - plan.held }, (x) => { plan.years = plan.held + x; draw(); }),
      own ? rate('Loan rate from now on', plan.rate_ahead, (x) => { plan.rate_ahead = x; }) : rate('Loan interest rate', plan.later_rate, (x) => { plan.first_rate = plan.later_rate = plan.rate_ahead = x; }));
    swap(boxes.more, ...[
      select('How you pay', Object.keys(rules.loans), plan.loan, (loan) => { useLoan(loan); form(); draw(); }),
      select('Who is buying', Object.keys(rules.buyers), plan.buyer, (x) => { plan.buyer = x; draw(); }),
      own && rate('Average loan rate so far', plan.later_rate, (x) => { plan.first_rate = plan.later_rate = x; }),
      slider('Loan, share of the price', { min: 0, max: Math.round(100 * (own ? rules.max_loan_before : rules.max_loan)), step: 5, value: Math.round(plan.loan_share * 100), show: (x) => `${x}%`, disabled: none }, set('loan_share', 100)),
      slider('Renovation', { min: 0, max: 200000, step: 5000, value: plan.renovation, show: exact }, set('renovation')),
      slider('Profit you want', { min: 0, max: 500000, step: 10000, value: plan.profit, show: exact }, set('profit')),
      select('Loan length (years)', Array.from({ length: plan.loan === 'Bank loan' || own ? 26 : 21 }, (_, i) => String(i + 5)), String(plan.loan_years), (x) => { plan.loan_years = +x; draw(); }),
      slider('Rent you save each month', { min: 0, max: 6000, step: 100, value: plan.monthly_rent_saved, show: exact }, set('monthly_rent_saved')),
      number('Running costs a month ($)', plan.monthly_costs, 20000, set('monthly_costs')),
      number('Your agent when buying (%)', 100 * plan.buying_agent, 5, set('buying_agent', 100)),
      number('Your agent when selling (%)', 100 * plan.selling_agent, 5, set('selling_agent', 100)),
      number('Legal and admin, buying ($)', plan.buying_fees, 100000, set('buying_fees')),
      number('Legal and admin, selling ($)', plan.selling_fees, 100000, set('selling_fees')),
      number('Savings would earn (%)', 100 * plan.savings_rate, 15, set('savings_rate', 100)),
      number('Paid from CPF (%)', 100 * plan.cpf_share, 100, set('cpf_share', 100)),
    ].filter(Boolean));
  }

  /** 'After 10 years', or for a flat already bought 'If you sell in 2 years'. */
  function when() {
    const ahead = plan.years - plan.held;
    return plan.bought ? `If you sell ${ahead ? `in ${plural(ahead)}` : 'now'}` : `After ${plural(plan.years)}`;
  }

  /** Costs, largest first, with the agents and the fees for buying and selling added up. */
  const biggest = (costs) => Object.entries(Object.entries(costs).reduce((all, [name, x]) => {
    const group = /agent/i.test(name) ? 'Agents' : /legal/i.test(name) ? 'Legal and admin fees' : name;
    return { ...all, [group]: (all[group] ?? 0) + x };
  }, {})).filter(([, x]) => Math.round(x)).sort((p, q) => Math.abs(q[1]) - Math.abs(p[1])).map(([name, x]) => [name, signed(x)]);

  function draw() {
    const t = target(plan, rules);
    const unset = plan.bought && !priceSet;
    boxes.answer.replaceChildren(
      el('p', { class: 'small' }, plan.profit ? `To make ${money(plan.profit)}, sell for` : 'To get your money back, sell for'),
      el('p', { class: 'big' }, money(t.money_back)),
      el('p', {}, `${when()}. That is ${percent(t.money_back / plan.price - 1)} in total, or ${percent(yearly(t.money_back, plan), 1)} a year.`),
      unset ? el('p', { class: 'note' }, b('First, set the price you paid. '), `It is at today's estimate, ${exact(plan.price)}, until you do.`) : '');
    const ahead = outlookAt(flat.value, plan.years - plan.held);
    const likely = unset ? 'Set the price you paid to find out.'
      : !ahead ? 'The outlook stops at 10 years, so there is nothing to compare this with.'
        : `${t.money_back <= ahead.low ? 'Probably. That is less than even the weak case.' : t.money_back <= ahead.mid ? 'More likely than not. It is below the middle case, but above the weak one.'
          : t.money_back <= ahead.high ? 'Maybe not. It is above the middle case, so there is a real chance of a loss.' : 'Unlikely. It is above even the strong case.'} This flat could be worth ${money(ahead.low)} to ${money(ahead.high)} by then.`;
    boxes.rest.replaceChildren(
      el('h2', {}, 'Where that comes from'),
      table(null, [[plan.bought ? 'Price you paid' : 'Price you pay', money(plan.price)], ...biggest(t.costs), ...(plan.profit ? [['Profit you want', signed(plan.profit)]] : []), ['Sell for', money(t.money_back)]], [...Array(1 + biggest(t.costs).length + (plan.profit ? 1 : 0)).fill(null), 'total']),
      el('p', { class: 'soft' }, `Leaving the money in savings at ${(100 * plan.savings_rate).toFixed(1)}% would do as well as selling for ${money(t.beat_savings)}.`),
      el('h2', {}, 'Could it sell for that?'), el('p', {}, likely),
      ...(plan.bought ? costsSoFar() : []));
    drawGrid();
    const sold = ifSoldFor(plan, t.money_back, rules);
    boxes.day.textContent = `If you sell for ${money(t.money_back)}: ${money(sold.loan_left)} repays the loan, ${money(sold.to_cpf)} goes back to your CPF account and `
      + `${sold.cash >= 0 ? `${money(sold.cash)} is left in cash` : `you top up ${money(-sold.cash)} in cash for the selling costs`}. The CPF part is still your money.`
      + (plan.loan_share && !plan.bought ? ` The loan costs ${exact(t.first_instalment)} a month.` : '');
  }

  /** What a past purchase has cost up to today. */
  function costsSoFar() {
    const s = soFar(plan, rules);
    const today = priceSet && plan.held >= rules.min_years && ifSoldFor({ ...plan, years: plan.held }, flat.value.price.price, rules);
    return [
      el('h2', {}, `Your costs since ${plan.bought}`),
      table(null, [...biggest(s.costs), ['Total so far', money(s.total)]], [...biggest(s.costs).map(() => null), 'total']),
      el('p', {}, [
        plan.loan_share && `You still owe about ${money(s.loan_left)} on the loan. `,
        today && b(`Sold today at the estimated ${money(flat.value.price.price)}, you would make ${today.profit >= 0 ? 'a profit' : 'a loss'} of ${money(Math.abs(today.profit))}.`),
      ].filter(Boolean)),
      el('p', { class: 'soft' }, `Uses the stamp duty and GST rules of ${plan.bought}. Fees and interest are estimates.`),
    ];
  }

  function drawGrid() {
    const goals = { 'Get your money back': 'money_back', 'Beat savings': 'beat_savings' };
    const rows = byYearAndRate(plan, goal, rules);
    swap(boxes.grid, select('Goal', Object.keys(goals), Object.keys(goals).find((g) => goals[g] === goal), (g) => { goal = goals[g]; drawGrid(); }),
      table([plan.bought ? 'Years from now' : 'Years', ...rows[0].sales.map((s) => (!plan.loan_share ? 'Sell for' : s.rate === null ? 'Your rate' : `${(100 * s.rate).toFixed(1)}%`))],
        rows.map((r) => [r.years === plan.held ? 'Now' : String(r.years - plan.held), ...r.sales.map((s) => money(s.sale))]), rows.map((r) => (r.years === plan.years ? 'on' : null))));
  }

  root.replaceChildren(
    el('h1', {}, 'What must I sell it for?'),
    el('div', { class: 'two' }, boxes.answer,
      el('div', { class: 'form' }, boxes.controls, fold('More options', boxes.more), boxes.about),
      el('div', { class: 'rest' }, boxes.rest,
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
    boxes.about.replaceChildren(`For the ${flat.type.toLowerCase()} flat at ${title(flat.place.name)}, floor ${flat.floor}, worth about ${money(flat.value.price.price)} today. `, el('a', { href: '#price' }, 'Change flat'));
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
  const place = name && places.get(name);
  if (place && flat?.place === place && flat.type === type && flat.floor === +floor && +flat.area.toFixed(1) === +area && flat.lease === (lease ?? '')) return;
  if (place) choose(place, { type, floor: +floor, area: +area, lease });
  else if (!flat) choose(places.get(START.name) ?? [...places.values()].find((p) => p.kind === 'block'), START);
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
  startProfit($('profit'));
  openPage();
}
addEventListener('hashchange', openPage);
openPage(); // show the right page at once, before the prices arrive
start();
