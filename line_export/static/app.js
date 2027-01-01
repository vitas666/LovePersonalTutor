import { $, api, askConsent, chatSource, day, el, errorText, finishJob, linkCitations, SAMPLE, showContext } from "./ui.js";
import { busiestHour, hourlyChart, weeklyChart } from "./charts.js";
import { buildHome } from "./home.js";
import { waiting } from "./progress.js";
import { showStart } from "./start.js";

const view = $("view"), home = $("home");
let status = { ai_ready: false, line_available: false };
let visit = 0; // 換頁後，較晚回來的舊資料不再覆蓋畫面

const page = (...kids) => el("div", { class: "wide" }, ...kids);
const n = (v) => v.toLocaleString();
const reportHash = (source, id) => `${source.hash}/report/${encodeURIComponent(id)}`;
const sampleNotice = () => el("p", { class: "notice" }, "這是虛構的範例，小晴和對話都不是真人。",
  " ", el("button", { type: "button", class: "cite", onclick: openAdd }, "分析我自己的聊天"));
// ---- 我的聊天 ----

function shareBar(chat) {
  const mine = chat.stats.messages[chat.me], theirs = chat.stats.messages[chat.other];
  const bar = el("div", { class: "share" }, el("i", { class: "is-me" }), el("i", { class: "is-other" }));
  bar.children[0].style.flex = mine;
  bar.children[1].style.flex = theirs;
  return el("div", {}, el("div", { class: "split-label" }, el("span", {}, `你 ${n(mine)} 則`), el("span", {}, `${chat.other} ${n(theirs)} 則`)), bar);
}

function person(chat) {
  if (chat.error) return el("div", { class: "person" }, el("strong", {}, chat.name), el("p", { class: "meta" }, chat.error));
  const [from, to] = chat.stats.period;
  return el("a", { class: "person", href: chatSource(chat.name).hash },
    el("div", {}, el("strong", {}, chat.name), el("span", { class: "meta" },
      `${day(from)}～${day(to)}，${chat.reports.length ? `${chat.reports.length} 份報告` : "還沒有報告"}`)),
    shareBar(chat));
}

async function showList() {
  const chats = await api("/api/chats");
  if (!chats.length) {
    return page(el("div", { class: "empty" }, el("h1", {}, "還沒有聊天記錄"),
      el("p", {}, "加入一段 LINE 聊天，馬上就能看到兩個人的互動數據。想先知道成果長什麼樣子，可以看範例。"),
      el("div", { class: "tools" }, el("button", { class: "primary", onclick: openAdd }, "加入聊天"), el("a", { class: "button", href: "#/sample" }, "看範例"))));
  }
  return page(el("div", { class: "head" }, el("h1", {}, "我的聊天"), el("button", { class: "primary", onclick: openAdd }, "加入聊天")),
    el("ul", { class: "people" }, chats.map((c) => el("li", {}, person(c)))));
}

// ---- 單一聊天 ----

function facts(chat) {
  const s = chat.stats, total = s.messages[chat.me] + s.messages[chat.other];
  const first = s.topics_started[chat.me], second = s.topics_started[chat.other];
  const opener = first === second ? "一樣多" : first > second ? "你" : chat.other;
  const fact = (value, label) => el("div", {}, el("b", {}, value), el("span", {}, label));
  return el("div", { class: "facts" }, fact(n(total), "則訊息"), fact(`${busiestHour(chat)} 點`, "聊得最多的時段"),
    fact(opener, "比較常主動開話題"), fact(s.calls.count ? `${s.calls.total_hours} 小時` : "沒有", `通話${s.calls.count ? `，共 ${s.calls.count} 次` : "紀錄"}`));
}

function compare(chat) {
  const s = chat.stats, row = (label, pick) => el("tr", {}, el("th", { scope: "row" }, label), [chat.me, chat.other].map((p) => el("td", { class: "num" }, pick(p))));
  return el("section", { class: "block" }, el("h2", {}, "兩個人的比較"), el("table", {},
    el("thead", {}, el("tr", {}, el("td"), el("th", { class: "num" }, el("i", { class: "key is-me" }), "你"), el("th", { class: "num" }, el("i", { class: "key is-other" }), chat.other))),
    el("tbody", {},
      row("訊息", (p) => n(s.messages[p])),
      row("主動開話題的次數", (p) => `${s.topics_started[p]} 次`),
      row("一般回覆時間", (p) => (s.median_reply_minutes[p] == null ? "—" : `${s.median_reply_minutes[p]} 分鐘`)),
      row("圖片", (p) => n(s.photos[p])))),
  el("p", { class: "hint" }, "數字只描述互動方式，不代表誰比較在乎。對話停了 1 小時以上，先傳訊息的人算主動開話題一次。"));
}

function reportsBlock(chat, source) {
  const list = chat.reports.length
    ? el("ul", { class: "reports" }, chat.reports.map((r) => el("li", {}, el("a", { href: reportHash(source, r.id) },
      source.sample ? "範例報告" : `${day(r.created)} ${r.created.slice(11, 16)}`, el("span", { "aria-hidden": "true" }, "→")))))
    : el("p", { class: "hint" }, "還沒有報告。產生後會附上原文，也可以列印。");
  if (source.sample) return el("section", { class: "block" }, el("h2", {}, "諮詢報告"), list);

  const message = el("div", { role: "status" }), total = chat.stats.messages[chat.me] + chat.stats.messages[chat.other];
  const button = el("button", { class: "primary", onclick: generate }, chat.reports.length ? "產生新的報告" : "產生諮詢報告");
  async function generate() {
    message.replaceChildren();
    const started = await askConsent({
      title: `產生與 ${chat.other} 的諮詢報告`,
      points: [
        `你們的 ${n(total)} 則訊息會送到戀愛家教的伺服器和 Anthropic 的 Claude 分析，Anthropic 會保留資料 30 天。`,
        "電話、信箱和完整網址會先移除，其他對話內容會完整送出。",
        "報告只會存在這台電腦。",
      ],
      label: `我了解裡面也包含 ${chat.other} 說的話，並同意送出。`,
      action: "確認並產生",
      askCode: true,
      run: (code) => api(`${source.api}/reports`, { method: "POST", json: { consent: true, code } }),
    });
    if (!started) return;
    button.disabled = true;
    const wait = waiting("可以先看別的頁面，但不要結束小幫手，也不要讓電腦睡眠。");
    message.replaceChildren(wait.node);
    try {
      const done = await finishJob(started.job, wait.update);
      // 使用者可能已離開，只有還在這一頁時才自動打開報告
      if (message.isConnected) location.hash = reportHash(source, done.report);
    } catch (e) {
      message.replaceChildren(errorText(e));
      button.disabled = false;
    } finally { wait.stop(); }
  }
  return el("section", { class: "block" }, el("h2", {}, "諮詢報告"), list, button, message);
}

function searchBlock(chat, source) {
  const out = el("div", { role: "status" }), input = el("input", { type: "search", id: "chat-search", maxlength: 60, autocomplete: "off", placeholder: "例如：週末" });
  let latest = 0, timer;
  const highlight = (text, q) => {
    const at = text.toLowerCase().indexOf(q.toLowerCase());
    return at < 0 ? [text] : [text.slice(0, at), el("mark", {}, text.slice(at, at + q.length)), text.slice(at + q.length)];
  };
  async function search() {
    const mine = ++latest, q = input.value.trim();
    if (!q) { out.replaceChildren(); return; }
    try {
      const { total, hits } = await api(`${source.api}/search?${new URLSearchParams({ q })}`);
      if (mine !== latest) return;
      out.replaceChildren(el("p", { class: "hint" }, total ? `找到 ${n(total)} 則${total > hits.length ? `，顯示最近 ${hits.length} 則` : ""}` : `沒有訊息包含「${q}」。`),
        el("ul", { class: "hits" }, hits.map((h) => el("li", {}, el("button", { type: "button",
          onclick: () => showContext(source, chat.other, { month: +h.date.slice(5, 7), day: +h.date.slice(8), time: h.time }) },
        el("span", { class: "meta" }, `${h.sender === chat.other ? h.sender : "你"}，${day(h.date)} ${h.time}`), el("br"), ...highlight(h.text, q))))));
    } catch (e) {
      if (mine === latest) out.replaceChildren(errorText(e));
    }
  }
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(search, 250); });
  return el("section", { class: "block" }, el("h2", {}, el("label", { for: "chat-search" }, "搜尋對話")), input, out);
}

function removeBlock(chat, source) {
  const out = el("div");
  const remove = async () => {
    const agreed = await askConsent({
      title: `刪除 ${chat.name} 的資料`,
      points: ["會刪除這台電腦上的聊天記錄、原始檔和所有報告，無法復原。", "LINE 裡的聊天不受影響。"],
      label: "我確定要永久刪除。",
      action: "永久刪除",
    });
    if (!agreed) return;
    try {
      await api(source.api, { method: "DELETE" });
      location.hash = "#/chats";
    } catch (e) { out.replaceChildren(errorText(e)); }
  };
  return el("section", {}, el("button", { class: "danger", onclick: remove }, "刪除這個聊天的資料"), out);
}

async function showChat(source) {
  const chat = await api(source.api), [from, to] = chat.stats.period;
  return page(source.sample ? sampleNotice() : null,
    source.sample ? null : el("a", { class: "back", href: "#/chats" }, "← 我的聊天"),
    el("h1", {}, chat.name), el("p", { class: "meta" }, `${day(from)}～${day(to)}`), facts(chat),
    el("div", { class: "columns" },
      el("div", { class: "stack" }, weeklyChart(chat), hourlyChart(chat), compare(chat)),
      el("div", { class: "stack side" }, reportsBlock(chat, source), searchBlock(chat, source), source.sample ? null : removeBlock(chat, source))));
}

// ---- 報告 ----

async function copyText(button, text) {
  try {
    await navigator.clipboard.writeText(text);
    button.textContent = "已複製";
  } catch {
    button.textContent = "無法複製，請手動選取文字";
  }
  setTimeout(() => { button.textContent = "複製這句話"; }, 2000);
}

async function showReport(source, id) {
  const [chat, { html }] = await Promise.all([api(source.api), api(`${source.api}/reports/${encodeURIComponent(id)}`)]);
  const article = el("article", { class: "report" });
  article.innerHTML = html; // 伺服器已停用報告裡的 HTML、連結與圖片
  for (const table of article.querySelectorAll("table")) {
    const wrap = el("div", { class: "scroll" });
    table.replaceWith(wrap);
    wrap.append(table);
  }
  linkCitations(article, source, chat.other);
  for (const quote of article.querySelectorAll("blockquote")) {
    const text = quote.textContent.trim().replace(/^「([^「」]*)」$/, "$1");
    quote.append(el("button", { type: "button", class: "copy", onclick: (e) => copyText(e.currentTarget, text) }, "複製這句話"));
  }
  const toc = el("nav", { class: "toc", "aria-label": "報告目錄" }, [...article.querySelectorAll("h2")].map((h) =>
    el("button", { type: "button", onclick: () => h.scrollIntoView() }, h.textContent.replace(/（.*$/, ""))));
  return page(source.sample ? sampleNotice() : null,
    el("div", { class: "head" }, el("a", { class: "back", href: source.hash }, `← ${chat.name}的數據`),
      el("div", { class: "tools" }, el("button", { type: "button", onclick: () => print() }, "列印或存成 PDF"))),
    toc, el("p", { class: "hint tools" }, "點標示的時間，可以看那句話的前後文。"), article);
}

// ---- 加入聊天 ----

function addError(e) {
  $("add-error").textContent = e?.message ?? "";
  $("add-error").hidden = !e;
}

function openAdd() {
  addError();
  $("upload-result").replaceChildren();
  $("add-dialog").showModal();
}

function finishAdd(name) {
  $("add-dialog").close();
  const { hash } = chatSource(name);
  if (location.hash === hash) route();
  else location.hash = hash;
}

async function upload(file, name = "") {
  addError();
  const out = $("upload-result"), form = new FormData();
  form.append("file", file);
  form.append("name", name);
  out.replaceChildren(el("p", { class: "working" }, "正在讀取…"));
  try {
    const result = await api("/api/chats", { method: "POST", form });
    if (result.name) { finishAdd(result.name); return; }
    out.replaceChildren(el("p", {}, "哪一位是你的聊天對象？"), el("div", { class: "choices" },
      result.choose.map((who) => el("button", { type: "button", onclick: () => upload(file, who) }, who))));
  } catch (e) {
    out.replaceChildren();
    addError(e);
  }
}

function wireAddDialog() {
  for (const button of document.querySelectorAll("[data-add]")) button.onclick = openAdd;
  $("file").onchange = (event) => {
    const [file] = event.target.files;
    if (file) upload(file);
    event.target.value = "";
  };
  const drop = $("drop");
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    const [file] = e.dataTransfer.files;
    if (file) upload(file);
  };
  $("go-start").onclick = () => $("add-dialog").close();
}

// ---- 換頁 ----

function decode(part) {
  try { return decodeURIComponent(part); } catch { return ""; }
}

async function route() {
  const mine = ++visit, [, kind = "", ...rest] = location.hash.split("/").map(decode);
  const isHome = !["chats", "chat", "sample", "start"].includes(kind);
  for (const link of document.querySelectorAll(".top nav a")) {
    const target = link.getAttribute("href").split("/")[1];
    if (target === kind || (target === "chats" && kind === "chat")) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (isHome) {
    view.replaceChildren();
    home.hidden = false;
    document.title = "戀愛家教";
    const section = kind === "home" && $(rest[0]);
    if (section) section.scrollIntoView();
    else scrollTo(0, 0);
    return;
  }
  let content, title = "我的聊天";
  try {
    if (kind === "chats") content = await showList();
    else if (kind === "start") {
      title = "開始分析";
      content = await showStart(page, rest[0]);
    }
    else {
      const source = kind === "sample" ? SAMPLE : chatSource(rest[0]), path = kind === "sample" ? rest : rest.slice(1);
      title = kind === "sample" ? "範例" : rest[0];
      content = await (path[0] === "report" ? showReport(source, path[1]) : showChat(source));
    }
  } catch (e) {
    content = page(el("a", { class: "back", href: "#/chats" }, "← 我的聊天"), errorText(e));
  }
  if (mine !== visit) return;
  home.hidden = true;
  view.replaceChildren(content);
  document.title = `${title}｜戀愛家教`;
  scrollTo({ top: 0, behavior: "instant" });
}

buildHome();
wireAddDialog();
try { status = await api("/api/status"); } catch { /* 各頁會自己顯示連線錯誤 */ }
$("line-section").hidden = !status.line_available;
addEventListener("hashchange", route);
route();
