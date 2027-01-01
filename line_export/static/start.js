// 同意後自動完成：找聊天室 → 儲存 → 計算數據，再到數據頁產生報告。
// 網址只能預先填好名稱，一定要使用者在這一頁勾選同意才會開始。
import { api, chatSource, el, errorText, finishJob } from "./ui.js";

const RECHECK = 3000; // 還沒就緒時自動重新檢查，使用者開完權限不必回來按按鈕

export async function showStart(page, name = "") {
  let setup = await api("/api/setup");
  const checks = el("ul", { class: "checks" }), message = el("div", { role: "status" });
  const input = el("input", { id: "start-name", autocomplete: "off", required: true, maxlength: 80 });
  input.value = name.slice(0, 80);
  const consentLine = el("input", { type: "checkbox", id: "start-line" });
  const go = el("button", { class: "primary big" }, "開始讀取並看數據");
  const why = el("p", { class: "hint", id: "start-why", role: "status" });
  const steps = el("ol", { class: "progress", hidden: true });
  let running = false;

  const ready = () => setup.line_available && setup.line_running && setup.trusted;
  // 說出還缺什麼，不要只讓按鈕變灰
  const missing = () => [
    !setup.line_available && "安裝 LINE 電腦版",
    setup.line_available && !setup.line_running && "打開 LINE",
    setup.line_available && !setup.trusted && "讓「輔助使用」權限生效（見「開始前的檢查」）",
    !consentLine.checked && "勾選同意操作 LINE",
  ].filter(Boolean);
  const update = () => {
    const todo = missing();
    why.textContent = running ? "" : todo.length ? `還需要：${todo.join("、")}。` : "可以開始了。";
    go.disabled = running || !ready() || !consentLine.checked;
  };

  // 結果顯示在按鈕旁邊。即使狀態沒變也要說，否則看起來像按鈕壞了
  const checked = el("p", { class: "hint", role: "status" });
  const say = (text) => { checked.textContent = text; };

  async function refresh() {
    if (running) return;
    say("正在檢查…");
    try {
      setup = await api("/api/setup");
      draw();
      const time = new Date().toLocaleTimeString("zh-TW", { hour12: false });
      say(ready() ? `${time} 檢查完成，可以開始了。`
        : setup.helper === undefined ? `${time} 小幫手還是舊的版本。請在 Dock 的「戀愛家教」圖示按右鍵，選「結束」，再重新打開。`
        : setup.line_available && setup.line_running ? `${time} 檢查完成，macOS 仍回報權限沒有生效。${setup.helper ? "如果設定裡已經開啟，請按「重設權限」。" : ""}`
          : `${time} 檢查完成，還有項目未就緒。`);
    } catch (e) { say(e.message); }
  }

  const permission = (path) => async () => {
    say("正在處理…");
    try {
      const { detail } = await api(path, { method: "POST" });
      setup = await api("/api/setup");
      draw();
      say(detail);
    } catch (e) { say(e.message); }
  };

  function draw() {
    const row = (ok, title, help, button) => el("li", { class: ok ? "ok" : "todo" },
      el("span", { class: "state" }, ok ? "就緒" : "未就緒"), el("div", {}, el("strong", {}, title), ok ? null : el("p", {}, help), ok ? null : button));
    checks.replaceChildren(
      row(setup.line_available, "已安裝 LINE 電腦版", "請先從 App Store 安裝 LINE，再回到這裡。"),
      row(setup.line_running, "LINE 已開啟", "請打開 LINE 並登入，介面語言要是繁體中文。"),
      row(setup.trusted, "允許操作 LINE", "需要 macOS 的「輔助使用」權限，只能由你在系統設定開啟。" + (setup.helper === undefined
        ? "小幫手有更新：請先結束「戀愛家教」再重新打開，然後回到這一頁。"
        : setup.helper ? "如果設定裡已經開啟，這裡卻還是未就緒，代表那是舊版小幫手的權限，請按「重設權限」再開啟一次。" : ""),
        el("div", { class: "choices" }, el("button", { type: "button", onclick: permission("/api/line/permission") }, "開啟權限設定"),
          setup.helper ? el("button", { type: "button", onclick: permission("/api/line/permission/reset") }, "重設權限") : null)));
    checks.append(el("li", { class: "recheck" }, el("button", { type: "button", class: "quiet", onclick: refresh }, "重新檢查"), checked));
    update();
  }

  const mark = (i, state) => { steps.children[i].className = state; };
  const plan = (labels) => { steps.replaceChildren(...labels.map((t) => el("li", {}, t))); steps.hidden = false; };

  function choose(query, found) {
    return new Promise((resolve) => {
      message.replaceChildren(el("p", {}, `沒有名稱完全是「${query}」的聊天室，你要找的是：`),
        el("div", { class: "choices" }, found.map((n) => el("button", { type: "button", onclick: () => resolve(n) }, n)),
          el("button", { type: "button", class: "quiet", onclick: () => resolve(null) }, "都不是")));
    });
  }

  async function readLine(name) {
    const { job } = await api("/api/line/export", { method: "POST", json: { name, consent: true } });
    return finishJob(job);
  }

  async function run(event) {
    event.preventDefault();
    const query = input.value.trim();
    if (running || !query || !consentLine.checked) return;
    running = true;
    update();
    plan(["在 LINE 找到並儲存聊天", "計算互動數據"]);
    message.replaceChildren(el("p", { class: "working" }, "進行中，請先不要操作 LINE。"));
    let at = 0;
    try {
      mark(0, "now");
      // 名稱完全相同就直接完成；沒有的話請使用者從相近的名稱裡選
      let saved = await readLine(query);
      if (saved.similar) {
        const chosen = await choose(query, saved.similar);
        if (!chosen) throw new Error("已取消，沒有讀取任何聊天。");
        message.replaceChildren(el("p", { class: "working" }, `正在處理「${chosen}」，請先不要操作 LINE。`));
        saved = await readLine(chosen);
        if (saved.similar) throw new Error(`LINE 裡找不到「${chosen}」。`);
      }
      const source = chatSource(saved.name);

      mark(at++, "done"); mark(at, "now");
      await api(source.api);
      mark(at, "done");
      if (steps.isConnected) location.hash = source.hash;
    } catch (e) {
      steps.querySelector(".now")?.setAttribute("class", "failed");
      message.replaceChildren(errorText(e));
    } finally {
      running = false;
      update();
    }
  }

  consentLine.onchange = update;
  draw();
  const timer = setInterval(async () => {
    if (!checks.isConnected) { clearInterval(timer); return; } // 已離開這一頁
    if (running || document.hidden || ready()) return;
    try {
      const next = await api("/api/setup");
      if (!running && JSON.stringify(next) !== JSON.stringify(setup)) { setup = next; draw(); say(ready() ? "已就緒，可以開始了。" : ""); }
    } catch { /* 下次再試；按下按鈕時會顯示錯誤 */ }
  }, RECHECK);
  return page(el("h1", {}, "自動分析一段 LINE 聊天"),
    el("p", { class: "lead" }, "確認以下項目並同意後，程式會在這台 Mac 上完成所有步驟。"),
    el("div", { class: "columns" },
      el("form", { class: "start-form", onsubmit: run },
        el("label", {}, "聊天對象在 LINE 顯示的名稱", input),
        el("p", { class: "hint" }, "名稱大小寫必須完全相符。只支援一對一的聊天，不支援群組。"),
        el("label", { class: "check" }, consentLine, el("span", {}, "我同意讓程式打開 LINE、搜尋這個名稱並儲存聊天。未讀訊息會變成已讀，對方看得到。程式不會傳送任何訊息。")),
        go, why, steps, message),
      el("section", { class: "block" }, el("h2", {}, "開始前的檢查"), checks)));
}
