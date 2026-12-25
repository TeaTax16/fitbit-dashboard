// HealthGrid widgets for iPhone, drawn by the free Scriptable app.
// Copy this from HealthGrid's Settings screen, which fills in your address on the next line.
const SERVER = "";

// Small:  type  sleep, recovery  or  steps  in the widget's Parameter box. Empty means sleep.
// Medium and large:  your grid.
// Lock screen:  the round one takes  sleep, recovery  or  steps  too.

const WHICH = String(args.widgetParameter || "").trim().toLowerCase();
const FAMILY = config.widgetFamily;

/* ---------- colours: the same as the page ---------- */
const BG = ["#f8f6f1", "#1f1f1f"];
const both = (light, dark) => Color.dynamic(new Color(light), new Color(dark));
// Cells are see-through on purpose. They look the same as on the page, and iOS's tinted home screen, which
// throws colours away and keeps only transparency, can still tell them apart.
function under(hex, bg, a) {
  const part = (h, i) => parseInt(h.slice(1 + i * 2, 3 + i * 2), 16);
  const mix = i => Math.max(0, Math.min(255, Math.round((part(hex, i) - (1 - a) * part(bg, i)) / a)));
  return new Color("#" + [0, 1, 2].map(i => mix(i).toString(16).padStart(2, "0")).join(""), a);
}
const cell = (light, la, dark, da) => Color.dynamic(under(light, BG[0], la), under(dark, BG[1], da));
const C = {
  bg: both(...BG), text: both("#1b1a17", "#f2efe6"), soft: both("#6b675c", "#9a968a"),
  ok: both("#2f7d55", "#7fc8a0"), bad: both("#c0453d", "#e5736b"),
  empty: cell("#eae6db", .12, "#2a2a28", .06),
  past: cell("#b1ab99", .55, "#6a665c", .45), pastNap: cell("#d2cdbe", .3, "#a39d8b", .7),
  now: both("#8a6500", "#fed566"), nowNap: cell("#d4ab42", .75, "#ffefc0", .97),
  cool: both("#3f6788", "#6c8ead"),
};
C.levels = [C.empty, cell("#f0dca0", .4, "#5a4f30", .3), cell("#e3bd52", .68, "#907b43", .55), cell("#bb8c1c", .9, "#c7a855", .78), C.now];

/* ---------- words and numbers ---------- */
const whole = v => Math.round(v).toString().replace(/\B(?=(\d{3})+$)/g, ",");
const hm = m => { m = Math.round(m); return m < 60 ? `${m}m` : `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m`; };
const signed = v => (v > 0 ? "+" : v < 0 ? "−" : "±") + whole(Math.abs(v));
const show = { sleep_total: hm, hrv: v => `${whole(v)} ms`, resting_hr: v => `${whole(v)} bpm`, steps: whole, active_minutes: v => `${whole(v)} min` };
const pad = n => String(n).padStart(2, "0");
const isoDay = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const weekday = iso => { const [y, m, d] = iso.split("-").map(Number); return ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][new Date(y, m - 1, d).getDay()]; };
const isToday = iso => iso === isoDay(new Date());
const clock = d => `${pad(d.getHours())}:${pad(d.getMinutes())}`;

/* ---------- getting the data ---------- */
async function load() {
  const files = FileManager.local(), path = files.joinPath(files.documentsDirectory(), "healthgrid.json");
  try {
    const ask = new Request(SERVER + "/api/widget");
    ask.timeoutInterval = 12;
    const text = await ask.loadString();
    if (ask.response.statusCode === 403) return { problem: "This Tailscale account can't open HealthGrid." };
    if (ask.response.statusCode !== 200) throw new Error("no data");
    const data = JSON.parse(text);
    files.writeString(path, text);
    return data;
  } catch (e) {   // Tailscale off, or the server is down: show the last numbers, with their time
    if (files.fileExists(path)) try { return { ...JSON.parse(files.readString(path)), offline: true }; } catch (e2) {}
    return { problem: SERVER ? "Can't reach HealthGrid. Is Tailscale on?" : "Copy this script again from HealthGrid's Settings." };
  }
}
// A short note when the numbers can't be taken as current, otherwise nothing.
function note(d) {
  if (d.signin) return "Sign in";
  const at = new Date(d.pulled_at);
  if (Date.now() - at < (d.offline ? 1 : 3) * 36e5) return "";
  return isToday(isoDay(at)) ? `at ${clock(at)}` : `${weekday(isoDay(at))} ${clock(at)}`;
}

/* ---------- pieces ---------- */
function text(into, words, font, colour) {
  const t = into.addText(words);
  t.font = font; t.textColor = colour || C.text; t.lineLimit = 1; t.minimumScaleFactor = .7;
  return t;
}
const label = Font.mediumSystemFont(12), small = Font.regularSystemFont(11), mono = Font.regularMonospacedSystemFont(11);
function row(into, height) {
  const s = into.addStack();
  s.layoutHorizontally(); s.centerAlignContent(); s.spacing = 0;
  if (height) s.size = new Size(0, height);
  return s;
}
function heading(into, name, d, when) {
  const s = row(into), n = note(d);
  text(s, name, label, C.soft); s.addSpacer(6);
  text(s, n || when, small, n ? C.bad : C.soft);
}
function block(into, w, h, colour, round) {
  const s = into.addStack();
  s.size = new Size(w, h); s.backgroundColor = colour; s.cornerRadius = round;
  return s;
}
// One column per day, split into cells and filled from the bottom, like the page's bar charts.
function columns(into, days, o) {
  const top = Math.max(...days.map(x => (x.value || 0) + (x.nap || 0)));
  const unit = Math.max(o.unit, Math.ceil(top / o.rows / o.step) * o.step);
  const gap = 2, w = Math.floor((o.width - 4 * (days.length - 1)) / days.length), h = Math.floor((o.height - gap * (o.rows - 1)) / o.rows);
  const s = row(into); s.spacing = 4;
  days.forEach((x, i) => {
    const now = i === days.length - 1, col = s.addStack(); col.layoutVertically(); col.spacing = gap;
    for (let r = o.rows - 1; r >= 0; r--) {
      const filled = v => Math.round(Math.max(0, Math.min(1, v / unit - r)) * h);
      const main = filled(x.value || 0), all = filled((x.value || 0) + (x.nap || 0));
      const c = block(col, w, h, all ? Color.clear() : C.empty, 2);
      if (!all) continue;
      c.layoutVertically(); c.spacing = 0;
      if (h > all) c.addSpacer(h - all);
      if (all > main) block(c, w, all - main, now ? C.nowNap : C.pastNap, main ? 0 : 1.5);
      if (main) block(c, w, main, now ? o.colour : C.past, all > main ? 0 : 1.5);
    }
  });
}
function strip(into, levels, size, gap, wide) {
  const s = row(into); s.spacing = gap;
  levels.forEach(v => block(s, wide || size, size, C.levels[v], Math.min(4, size * .16)));
}

/* ---------- home screen ---------- */
// Widget sizes in points. Rounded down where phones differ, so nothing is ever cut off.
function room() {
  if (Device.isPad()) return { side: 141, wide: 305 };
  const w = Math.min(Device.screenSize().width, Device.screenSize().height);
  return w >= 428 ? { side: 170, wide: 364 } : w >= 414 ? { side: 157, wide: 348 } : w >= 390 ? { side: 158, wide: 338 } : { side: 148, wide: 321 };
}
const EDGE = 14, inner = room().side - 2 * EDGE;

function bigNumber(w, value, sub, colour) {
  w.addSpacer(4);
  text(w, value, Font.semiboldMonospacedSystemFont(26));
  text(w, sub, small, colour || C.soft);
  w.addSpacer();
}
function sleep(w, d) {
  const s = d.sleep; if (!s) return empty(w, "Sleep");
  heading(w, "Sleep", d, isToday(s.date) ? "Last night" : weekday(s.date));
  bigNumber(w, hm(s.value), s.nap ? `+ ${hm(s.nap)} nap` : s.avg_7d ? `${signed(s.value - s.avg_7d)} min vs 7-day` : "asleep");
  columns(w, s.days, { width: inner, height: inner - 80, rows: 5, unit: 120, step: 60, colour: C.now });
}
function recovery(w, d) {
  const h = d.hrv, r = d.resting_hr; if (!h) return empty(w, "Recovery");
  const change = h.avg_30d ? Math.round(100 * (h.value / h.avg_30d - 1)) : null;
  heading(w, "HRV", d, isToday(h.date) ? "Today" : weekday(h.date));
  bigNumber(w, `${whole(h.value)} ms`, change == null ? "no average yet" : `${signed(change)}% vs 30-day`, change >= 10 ? C.ok : change != null && change <= -15 ? C.bad : C.soft);
  strip(w, h.levels, Math.floor((inner - 4 * 6) / 7), 4);
  if (r) { w.addSpacer(8); const s = row(w); text(s, "Resting HR", small, C.soft); s.addSpacer(); text(s, `${whole(r.value)} bpm`, mono); }
}
function steps(w, d) {
  const s = d.steps; if (!s) return empty(w, "Steps");
  heading(w, "Steps", d, isToday(s.date) ? "Today" : weekday(s.date));
  bigNumber(w, whole(s.value), s.avg_7d ? `7-day average ${whole(s.avg_7d)}` : "steps");
  columns(w, s.days, { width: inner, height: inner - 80, rows: 5, unit: 2000, step: 1000, colour: C.cool });
}
function brand(w, d) {
  const s = row(w), n = note(d);
  text(s, "Health", Font.semiboldSystemFont(12)); text(s, "Grid", Font.regularSystemFont(12), C.soft); s.addSpacer();
  text(s, n || `synced ${clock(new Date(d.pulled_at))}`, small, n ? C.bad : C.soft);
}
function grid(w, d) {
  brand(w, d); w.addSpacer();
  const name = 66, value = 56, gap = 3, n = d.grid[0] ? d.grid[0].levels.length : 1;
  const size = Math.floor(((room().wide - 2 * EDGE - name - value + gap) / n - gap) * 2) / 2;
  d.grid.forEach((g, i) => {
    if (i) w.addSpacer(5);
    const s = row(w, 16), a = row(s, 16); a.size = new Size(name, 16); text(a, g.name, small, C.soft); a.addSpacer();
    strip(s, g.levels, size, gap);
    const b = row(s, 16); b.size = new Size(value, 16); b.addSpacer(); text(b, show[g.key](g.value), mono);
  });
}
function bigGrid(w, d) {
  brand(w, d);
  const gap = 4, n = d.grid[0] ? d.grid[0].levels.length : 1, size = Math.floor(((room().wide - 2 * EDGE + gap) / n - gap) * 2) / 2;
  d.grid.forEach(g => {
    w.addSpacer();
    const s = row(w); text(s, g.name, label, C.soft); s.addSpacer(); text(s, show[g.key](g.value), Font.mediumMonospacedSystemFont(13));
    w.addSpacer(5); strip(w, g.levels, size, gap);
  });
}
function empty(w, name) { text(w, name, label, C.soft); w.addSpacer(); text(w, "No data yet", small, C.soft); }

/* ---------- lock screen ---------- */
const short = v => v >= 1000 ? `${(Math.floor(v / 100) / 10).toFixed(1)}k` : whole(v);
const facts = d => [
  d.sleep && ["Sleep", hm(d.sleep.value), d.sleep.date], d.hrv && ["HRV", `${whole(d.hrv.value)} ms`, d.hrv.date], d.steps && ["Steps", whole(d.steps.value), d.steps.date],
].filter(Boolean);
function lockWide(w, d) {
  facts(d).forEach(([name, value, date]) => {
    const s = row(w); text(s, isToday(date) ? name : `${name}, ${weekday(date)}`, Font.regularSystemFont(13)).textOpacity = .7; s.addSpacer(); text(s, value, Font.semiboldSystemFont(13));
  });
}
function lockRound(w, d) {
  const pick = WHICH.startsWith("step") ? d.steps && ["STEPS", short(d.steps.value)]
    : WHICH.startsWith("rec") || WHICH.startsWith("hrv") ? d.hrv && ["HRV", whole(d.hrv.value)]
    : d.sleep && ["SLEEP", `${Math.floor(Math.round(d.sleep.value) / 60)}:${pad(Math.round(d.sleep.value) % 60)}`];
  w.addAccessoryWidgetBackground = true;
  const [name, value] = pick || ["", "–"];
  text(w, name, Font.mediumSystemFont(9)).centerAlignText();
  text(w, value, Font.semiboldSystemFont(18)).centerAlignText();
}
function lockLine(w, d) {
  w.addText([d.sleep && hm(d.sleep.value), d.hrv && `HRV ${whole(d.hrv.value)}`, d.steps && `${short(d.steps.value)} steps`].filter(Boolean).join(" · ") || "No data yet");
}

/* ---------- put it together ---------- */
function build(d, family, which) {
  const w = new ListWidget(), lock = family.startsWith("accessory");
  w.spacing = 0;
  w.refreshAfterDate = new Date(Date.now() + 15 * 6e4);   // the soonest iOS may ask again; it decides when
  if (!lock) { w.backgroundColor = C.bg; w.setPadding(EDGE, EDGE, EDGE, EDGE); }
  if (d.problem) { const t = w.addText(lock ? "HealthGrid: no data" : d.problem); t.font = small; if (!lock) t.textColor = C.soft; return w; }
  const about = which.startsWith("rec") || which.startsWith("hrv") ? [recovery, "heart"] : which.startsWith("step") ? [steps, "activity"] : [sleep, "sleep"];
  const [draw, screen] = { accessoryRectangular: [lockWide, "today"], accessoryCircular: [lockRound, about[1]], accessoryInline: [lockLine, "today"],
    medium: [grid, "today"], large: [bigGrid, "today"], extraLarge: [bigGrid, "today"] }[family] || about;
  w.url = `${SERVER}/#${d.signin ? "today" : screen}`;
  draw(w, d);
  return w;
}

const data = await load();
if (FAMILY) Script.setWidget(build(data, FAMILY, WHICH));
else {   // opened in Scriptable: pick one to look at
  const ask = new Alert(); ask.title = "HealthGrid"; ask.message = data.problem || "Preview a widget";
  ["Sleep", "Recovery", "Steps", "Grid", "Large grid"].forEach(n => ask.addAction(n));
  ask.addCancelAction("Close");
  const i = await ask.presentSheet();
  if (i >= 0 && i < 3) await build(data, "small", ["sleep", "recovery", "steps"][i]).presentSmall();
  if (i === 3) await build(data, "medium", "").presentMedium();
  if (i === 4) await build(data, "large", "").presentLarge();
}
Script.complete();
