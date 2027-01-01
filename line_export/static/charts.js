// 兩人堆疊長條圖：你在下、對方在上。附提示框和表格。
import { el } from "./ui.js";

const SVG = "http://www.w3.org/2000/svg";
function svg(tag, attrs, text) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (text != null) node.textContent = text;
  return node;
}

function niceTop(max) {
  const step = 10 ** Math.floor(Math.log10(Math.max(max, 1)));
  return Math.max(2, [1, 2, 4, 5, 10].map((m) => m * step).find((t) => t >= max));
}

// rows: [{ label, detail, me, other }]
function stacked({ title, unit, other, rows, note }) {
  const top = niceTop(Math.max(...rows.map((r) => r.me + r.other)));
  const box = el("div", { class: "chart" });
  const H = 200, base = 172, left = 44;

  function draw() {
    const W = box.clientWidth;
    if (!W) return;
    const y = (v) => base - (v / top) * (base - 12);
    const band = (W - left) / rows.length, bar = Math.min(24, band * 0.7);
    const every = Math.ceil(46 / band);
    const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "group", "aria-label": title });
    for (const v of [0, top / 2, top]) {
      root.append(svg("line", { class: "grid", x1: left, x2: W, y1: y(v), y2: y(v) }),
        svg("text", { x: left - 8, y: y(v) + 4, "text-anchor": "end" }, v.toLocaleString()));
    }
    const tip = el("div", { class: "tip", hidden: true });
    rows.forEach((r, i) => {
      const x = left + band * i + (band - bar) / 2, split = y(r.me), end = y(r.me + r.other);
      // 兩段之間留 2px，只有最上端是圓角
      const segment = (from, to, color, cap) => {
        const h = from - to;
        if (h <= 0) return;
        const c = cap ? Math.min(4, h, bar / 2) : 0;
        const path = svg("path", { d: `M${x} ${from}V${to + c}Q${x} ${to} ${x + c} ${to}H${x + bar - c}Q${x + bar} ${to} ${x + bar} ${to + c}V${from}Z` });
        path.style.fill = color;
        root.append(path);
      };
      segment(base, split, "var(--me)", !r.other);
      segment(split - (r.me ? 2 : 0), end, "var(--other)", true);
      if (i % every === 0) root.append(svg("text", { x: x + bar / 2, y: H - 8, "text-anchor": "middle" }, r.label));
      const hit = svg("rect", { class: "hit", x: left + band * i, y: 4, width: band, height: base - 4,
        tabindex: 0, role: "img", "aria-label": `${r.detail}：你 ${r.me}，${other} ${r.other}` });
      const show = () => {
        const line = (cls, value, name) => el("div", {}, el("span", { class: `stroke ${cls}` }), el("b", {}, String(value)), ` ${name}`);
        tip.replaceChildren(el("div", {}, r.detail), line("is-other", r.other, other), line("is-me", r.me, "你"));
        tip.hidden = false;
        const middle = left + band * (i + 0.5);
        tip.style.left = `${Math.max(0, Math.min(W - tip.offsetWidth, middle - tip.offsetWidth / 2))}px`;
      };
      const hide = () => { tip.hidden = true; };
      hit.addEventListener("pointerenter", show);
      hit.addEventListener("pointerleave", hide);
      hit.addEventListener("focus", show);
      hit.addEventListener("blur", hide);
      root.append(hit);
    });
    box.replaceChildren(root, tip);
  }
  new ResizeObserver(draw).observe(box);

  const number = (v) => el("td", { class: "num" }, String(v));
  return el("section", { class: "block" }, el("h2", {}, title), note && el("p", { class: "hint" }, note),
    el("div", { class: "legend" }, el("span", {}, el("i", { class: "key is-me" }), "你"), el("span", {}, el("i", { class: "key is-other" }), other)),
    box,
    el("details", {}, el("summary", {}, "用表格看數字"), el("table", {},
      el("thead", {}, el("tr", {}, el("th", {}, unit), el("th", { class: "num" }, "你"), el("th", { class: "num" }, other))),
      el("tbody", {}, rows.map((r) => el("tr", {}, el("td", {}, r.detail), number(r.me), number(r.other)))))));
}

// 超過 20 週時改以月為單位，避免長條太擠
export function weeklyChart(chat) {
  const weeks = Object.entries(chat.stats.weekly_messages), byMonth = weeks.length > 20;
  const groups = new Map();
  for (const [week, count] of weeks) {
    const key = byMonth ? week.slice(0, 7) : week, sum = groups.get(key) ?? { me: 0, other: 0 };
    sum.me += count[chat.me];
    sum.other += count[chat.other];
    groups.set(key, sum);
  }
  const unit = byMonth ? "月" : "週";
  return stacked({ title: `每${unit}訊息數`, unit, other: chat.other, rows: [...groups].map(([key, v]) => {
    const label = byMonth ? key.replace("-", "/") : `${+key.slice(5, 7)}/${+key.slice(8)}`;
    return { ...v, label, detail: byMonth ? label : `${label} 起的一週` };
  }) });
}

export function busiestHour(chat) {
  const totals = chat.hours[chat.me].map((v, i) => v + chat.hours[chat.other][i]);
  return totals.indexOf(Math.max(...totals));
}

export function hourlyChart(chat) {
  return stacked({ title: "最常在什麼時候聊", unit: "時段", other: chat.other,
    rows: chat.hours[chat.me].map((me, h) => ({ me, other: chat.hours[chat.other][h], label: String(h), detail: `${h}:00～${h}:59` })) });
}
