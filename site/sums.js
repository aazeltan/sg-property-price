// The sums behind the page, kept apart from it so tests can check them against the Python versions.
// `common` is data/index.json. tests/test_site.py compares every function here with src/sgprice.

const add = (list) => list.reduce((a, b) => a + b, 0);

/** Height at x on straight lines through the points, flat beyond both ends. */
export function between(xs, ys, x) {
  if (x <= xs[0]) return ys[0];
  for (let i = 1; i < xs.length; i++) {
    if (x <= xs[i]) return ys[i - 1] + (ys[i] - ys[i - 1]) * (x - xs[i - 1]) / (xs[i] - xs[i - 1]);
  }
  return ys[ys.length - 1];
}

/** Price, reasons and outlook of one flat: PriceService.value. `flat` is a stored record. */
export function valueOf(flat, floor, area, common, live = null) {
  // Streets and towns say where their floor bands start; blocks use HDB's bands of 3
  const band = flat.bands[flat.starts ? flat.starts.findLastIndex((f) => f <= floor) : Math.ceil(floor / 3) - 1];
  const at = (key) => 100 * between(flat.sizes, band[key], area);
  const price = live?.price ?? { price: at('price'), low: at('low'), high: at('high') };
  let [average, ...effects] = band.why.map((x) => 100 * x);
  let reasons = Object.fromEntries(common.reasons.slice(1).map((name, i) => [name, effects[i]]));
  // Reasons are stored for the median size. Only the size differs here, so the rest of the gap belongs to it
  reasons['Size and flat type'] += price.price - average - add(effects);
  if (live) [average, reasons] = [live.average_flat, live.reasons]; // from the model just now, for this exact size
  const lease = band.lease ?? flat.lease;
  const outlook = outlookOf(price, lease, band.ageing ?? flat.ageing, common.outlook);
  return {
    price, average, lease, outlook, blocks: band.blocks, leases: band.leases,
    reasons: Object.entries(reasons).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])),
    whatIf: common.scenarios.map((s) => ({
      ...s, prices: outlook.map((o) => ({ years: o.years, price: o.mid * Math.exp(s.change), real: o.real.mid * Math.exp(s.change) })),
    })),
  };
}

/** Weak, middle and strong prices later: Outlook.forecast. `ageing` is the log growth lost to a shorter lease. */
function outlookOf(price, lease, ageing, o) {
  return o.years.map((years, i) => {
    const parts = { inflation: o.inflation * years, market: o.growth * years + o.usual[i], ageing: -ageing[i] };
    const mid = add(Object.values(parts));
    const spread = Math.hypot(o.spread[i], Math.log(price.high / price.low) / 2);
    const cases = { low: price.price * Math.exp(mid - spread), mid: price.price * Math.exp(mid), high: price.price * Math.exp(mid + spread) };
    const real = Object.fromEntries(Object.entries(cases).map(([k, v]) => [k, v / Math.exp(parts.inflation)]));
    const perLog = price.price * (Math.abs(mid) > 1e-9 ? Math.expm1(mid) / mid : 1); // so the parts add up in dollars
    const effects = Object.fromEntries(Object.entries(parts).map(([k, v]) => [k, v * perLog]));
    return { years, ...cases, real, effects, leaseThen: lease - years };
  });
}

/** The outlook in between its horizons, or null beyond the last one: profit.outlook_at. */
export function outlookAt(value, years) {
  const points = [{ years: 0, low: value.price.low, mid: value.price.price, high: value.price.high }, ...value.outlook];
  if (years > points[points.length - 1].years) return null;
  const xs = points.map((p) => p.years);
  return Object.fromEntries(['low', 'mid', 'high'].map((k) => [k, Math.exp(between(xs, points.map((p) => Math.log(p[k])), years))]));
}

/** The rule in force in a year, or the latest one: profit.rule. */
export const rule = (byYear, year) => byYear[Math.max(...Object.keys(byYear).map(Number).filter((y) => !year || y <= year))];

/** Buyer's Stamp Duty and the additional duty: profit.stamp_duty. */
export function stampDuty(price, extra, rules, year) {
  let duty = 0;
  let left = price;
  for (const [size, rate] of rule(rules.duty, year)) {
    duty += Math.min(left, size ?? Infinity) * rate;
    left = Math.max(0, left - (size ?? Infinity));
  }
  const down = (x) => Math.floor(Math.round(x * 1e6) / 1e6);
  return [down(duty), down(price * extra)];
}

function instalment(balance, rate, months) {
  const r = rate / 12;
  return r === 0 ? balance / months : balance * r / (1 - (1 + r) ** -months);
}

/** Each monthly instalment until the sale, and what is still owed then. */
function repay(plan, rules) {
  let balance = plan.price * plan.loan_share;
  const months = plan.loan_years * 12;
  const paid = [];
  let rate = 0;
  let amount = 0;
  for (let month = 0; month < Math.min(plan.years * 12, months); month++) {
    if ([0, rules.intro_years * 12, plan.held * 12].includes(month)) { // the only months when the rate can change
      const ahead = plan.held && month >= plan.held * 12;
      rate = ahead ? plan.rate_ahead : month < rules.intro_years * 12 ? plan.first_rate : plan.later_rate;
      amount = instalment(balance, rate, months - month);
    }
    balance += balance * rate / 12 - amount;
    paid.push(amount);
  }
  return [paid, Math.max(0, balance)];
}

/** Value at the sale of money paid at the start and at the end of each month. */
function grow(first, monthly, rate, years) {
  return first * (1 + rate) ** years + add(monthly.map((x, i) => x * (1 + rate) ** ((years * 12 - i - 1) / 12)));
}

function buyingCosts(plan, rules) {
  const [duty, extraDuty] = stampDuty(plan.price, rule(rules.buyers[plan.buyer], plan.bought), rules, plan.bought);
  return {
    'Stamp duty': duty, 'Additional stamp duty': extraDuty, 'Your agent when buying': plan.price * plan.buying_agent * (1 + rule(rules.gst, plan.bought)),
    'Legal and admin fees when buying': plan.buying_fees + Math.min(rules.mortgage_duty_cap, plan.price * plan.loan_share * rules.mortgage_duty),
    Renovation: plan.renovation,
  };
}
const notZero = (costs) => Object.fromEntries(Object.entries(costs).filter(([, v]) => v));

/** CPF used, with interest, which goes back to your CPF account at the sale. */
function cpfRefund(plan, instalments, years, rules) {
  const down = plan.price * (1 - plan.loan_share);
  const cashFirst = plan.loan === 'Bank loan' ? plan.price * rules.bank_min_cash : 0;
  return grow(Math.min(down * plan.cpf_share, Math.max(0, down - cashFirst)), instalments.map((x) => x * plan.cpf_share), rules.cpf_rate, years);
}

/** What a flat bought in the past has cost up to today: profit.so_far. */
export function soFar(plan, rules) {
  const [paid, owed] = repay({ ...plan, years: plan.held }, rules);
  const months = plan.held * 12;
  const borrowed = plan.price * plan.loan_share;
  const costs = { ...buyingCosts(plan, rules), 'Loan interest': add(paid) + owed - borrowed, 'Running costs': plan.monthly_costs * months, 'Rent saved': -plan.monthly_rent_saved * months };
  return {
    costs: notZero(costs), total: add(Object.values(costs)), loan_left: owed, loan_repaid: borrowed - owed,
    instalment_now: repay({ ...plan, years: plan.held + 1 }, rules)[0][months] ?? 0,
    cpf_refund: cpfRefund(plan, Array.from({ length: months }, (_, m) => paid[m] ?? 0), plan.held, rules),
  };
}

/** The sale prices that give your money back and that beat savings: profit.target. */
export function target(plan, rules) {
  const borrowed = plan.price * plan.loan_share;
  const buying = buyingCosts(plan, rules);
  const [paid, owed] = repay(plan, rules);
  const months = plan.years * 12;
  const instalments = Array.from({ length: months }, (_, m) => paid[m] ?? 0);
  const monthly = instalments.map((x) => x + plan.monthly_costs - plan.monthly_rent_saved);
  const upfront = plan.price - borrowed + add(Object.values(buying));
  const sellingAgent = plan.selling_agent * (1 + rule(rules.gst));
  const sellFor = (own) => Math.max(0, (own + owed + plan.selling_fees + plan.profit) / (1 - sellingAgent));
  const own = grow(upfront, monthly, 0, plan.years);
  const ownWithSavings = grow(upfront, monthly, plan.savings_rate, plan.years);
  const moneyBack = sellFor(own);
  const costs = {
    ...buying, 'Loan interest': add(paid) + owed - borrowed, 'Running costs': plan.monthly_costs * months,
    'Rent saved': -plan.monthly_rent_saved * months, 'Your agent when selling': moneyBack * sellingAgent,
    'Legal and admin fees when selling': plan.selling_fees,
  };
  return {
    money_back: moneyBack, beat_savings: sellFor(ownWithSavings), costs: notZero(costs),
    first_instalment: paid[0] ?? 0, loan_left: owed, cpf_refund: cpfRefund(plan, instalments, plan.years, rules), own_money: own, own_money_with_savings: ownWithSavings,
  };
}

export const yearly = (sale, plan) => (sale / plan.price) ** (1 / plan.years) - 1;

/** The target for each selling year and loan rate: profit.by_year_and_rate. A null rate means the plan's own.
 *  For a flat already bought, rows start from now and a new rate only applies from now on. */
export function byYearAndRate(plan, goal, rules) {
  const years = [...new Set([...(plan.held ? rules.grid_ahead.map((x) => plan.held + x).filter((x) => x >= rules.min_years) : rules.grid_years), plan.years])].sort((a, b) => a - b);
  const rates = plan.loan_share ? [null, ...rules.grid_rates] : [null];
  return years.map((y) => ({
    years: y,
    sales: rates.map((rate) => {
      const sale = target({ ...plan, years: y, ...(rate === null ? {} : plan.held ? { rate_ahead: rate } : { first_rate: rate, later_rate: rate }) }, rules)[goal];
      return { rate, sale, rise: sale / plan.price - 1 };
    }),
  }));
}

/** Profit at a given sale price, and who gets the money: profit.if_sold_for. */
export function ifSoldFor(plan, sale, rules) {
  const t = target(plan, rules);
  const left = sale * (1 - plan.selling_agent * (1 + rule(rules.gst))) - plan.selling_fees - t.loan_left;
  const toCpf = Math.min(t.cpf_refund, Math.max(0, sale - t.loan_left));
  return { sale, profit: left - t.own_money, against_savings: left - t.own_money_with_savings, loan_left: t.loan_left, to_cpf: toCpf, cash: left - toCpf };
}

/** Addresses matching what was typed, best first. Handles "blk 684b cck cres" style shortcuts. */
export function search(text, places, abbreviations, limit = 40) {
  const words = text.toUpperCase().replace(/\b(BLK|BLOCK)\b/g, ' ').replace(/[^A-Z0-9.'/ ]/g, ' ').split(' ').filter(Boolean);
  if (!words.length) return places.slice(0, limit);
  const fits = (place, word) => {
    const full = abbreviations[word];
    return place.words.some((w) => w.startsWith(word) || (full && w === full)) || place.initials.startsWith(word);
  };
  const score = (p) => (p.words[0] === words[0] ? 0 : p.kind === 'town' ? 1 : p.kind === 'street' ? 2 : 3);
  return places.filter((p) => words.every((w) => fits(p, w))).map((p, i) => [score(p), i, p])
    .sort((a, b) => a[0] - b[0] || a[1] - b[1]).slice(0, limit).map((x) => x[2]);
}
