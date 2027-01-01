// 共用工具。聊天內容與名稱一律以純文字放進頁面。
export const $ = (id) => document.getElementById(id);

export function el(tag, attrs = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v === true) node.setAttribute(k, "");
    else if (v !== false && v != null) node.setAttribute(k, v);
  }
  node.append(...kids.flat().filter((k) => k != null));
  return node;
}

export async function api(path, { method = "GET", json, form } = {}) {
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: { "X-App": "1", ...(json ? { "Content-Type": "application/json" } : {}) },
      body: json ? JSON.stringify(json) : form,
    });
  } catch {
    throw new Error("連不上程式。請確認終端機視窗還開著，再重新整理。");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof body.detail === "string" ? body.detail : "操作沒有成功，請再試一次。");
  }
  return body;
}

export async function finishJob(id, onProgress = () => {}) {
  for (;;) {
    const job = await api(`/api/jobs/${id}`);
    if (job.state === "done") return job;
    if (job.state === "failed") throw new Error(job.detail);
    onProgress(job.progress);
    await new Promise((r) => setTimeout(r, 1500));
  }
}

export const day = (iso) => iso.slice(0, 10).replaceAll("-", "/");
export const errorText = (e) => el("p", { class: "error", role: "alert" }, e.message);

// 範例和真實聊天共用同一套頁面，只有網址不同
export const SAMPLE = { api: "/api/sample", hash: "#/sample", sample: true };
export const chatSource = (name) => ({
  api: `/api/chats/${encodeURIComponent(name)}`,
  hash: `#/chat/${encodeURIComponent(name)}`,
});

// 同意視窗：沒有勾選就不能繼續。askCode 為 true 時也要輸入通行碼。
// run 失敗時把原因留在視窗裡，可以直接修正再試；成功才關閉並回傳結果，取消時回傳 null。
let lastCode = ""; // 只記在這個分頁

export function askConsent({ title, points, label, action, askCode = false, run = async () => true }) {
  const dialog = $("consent-dialog"), check = $("consent-check"), ok = $("consent-ok"), message = $("consent-message");
  const code = el("input", { type: "password", id: "consent-code", autocomplete: "off", maxlength: 100, value: lastCode });
  $("consent-title").textContent = title;
  $("consent-body").replaceChildren(el("ul", {}, points.map((p) => el("li", {}, p))),
    ...(askCode ? [el("label", { for: "consent-code" }, "請輸入通行碼"), code] : []));
  $("consent-label").textContent = label;
  ok.textContent = action;
  message.replaceChildren();
  check.checked = false;
  const update = (busy = false) => { ok.disabled = busy || !check.checked || (askCode && !code.value.trim()); };
  update();
  check.onchange = code.oninput = () => update();
  dialog.showModal();
  return new Promise((resolve) => {
    let result;
    ok.onclick = async () => {
      update(true);
      message.replaceChildren(askCode ? el("p", { class: "working" }, "正在核對通行碼…") : "");
      try {
        result = await run(code.value.trim());
        if (askCode) lastCode = code.value.trim();
        dialog.close();
        resolve(result); // 不等關閉事件，立刻顯示等待畫面
      } catch (e) { message.replaceChildren(errorText(e)); }
      update();
    };
    code.onkeydown = (e) => { if (e.key === "Enter" && !ok.disabled) ok.click(); };
    $("consent-cancel").onclick = () => dialog.close();
    dialog.onclose = () => resolve(null);
  });
}

const KINDS = { image: "圖片", video: "影片", sticker: "貼圖", audio: "語音訊息", file: "檔案", album: "相簿" };

// 打開對話原文，並標出被引用的那一則
export async function showContext(source, other, { month, day: date, time }) {
  const body = $("context-body");
  body.replaceChildren(el("p", { class: "working" }, "正在找原文…"));
  $("context-dialog").showModal();
  try {
    const query = new URLSearchParams({ month, day: date, time });
    const { messages } = await api(`${source.api}/context?${query}`);
    let last = "";
    body.replaceChildren(...messages.flatMap((m) => {
      const heading = m.date !== last ? [el("p", { class: "stamp" }, day(m.date))] : [];
      last = m.date;
      if (!m.sender) return [...heading, el("p", { class: "stamp" }, m.text)];
      const mine = m.sender !== other;
      return [...heading,
        el("div", { class: `bubble${mine ? " mine" : ""}${m.cited ? " cited" : ""}` }, KINDS[m.kind] ? `［${KINDS[m.kind]}］` : m.text),
        el("span", { class: "time" }, `${mine ? "你" : m.sender} ${m.time}`)];
    }));
    body.querySelector(".cited")?.scrollIntoView({ block: "center", behavior: "instant" });
  } catch (e) {
    body.replaceChildren(errorText(e));
  }
}

const STAMP = /(\d{1,2})\/(\d{1,2}) (\d{1,2}:\d{2})/g;

// 把「12/15 16:15」這類引用變成可以打開原文的按鈕
export function linkCitations(root, source, other) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  for (const node of nodes) {
    const parts = [];
    let end = 0;
    for (const m of node.data.matchAll(STAMP)) {
      const where = { month: m[1], day: m[2], time: m[3].padStart(5, "0") };
      parts.push(node.data.slice(end, m.index), el("button", { type: "button", class: "cite",
        title: "看對話原文", onclick: () => showContext(source, other, where) }, m[0]));
      end = m.index + m[0].length;
    }
    if (parts.length) node.replaceWith(...parts, node.data.slice(end));
  }
  return root;
}
