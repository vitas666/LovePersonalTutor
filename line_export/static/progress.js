// 等待報告的畫面：轉圈動畫、目前階段、進度條和已等待的時間。
// 公開網站和小幫手各有一份，內容必須相同，由 test_public_site.py 檢查。
import { el } from "./ui.js";

export function waiting(note) {
  const stage = el("strong", {}, "正在閱讀你們的對話…"), time = el("span", { class: "hint", "aria-hidden": "true" });
  const fill = el("i"), bar = el("div", { class: "bar reading", role: "progressbar", "aria-label": "報告進度", "aria-valuemin": 0, "aria-valuemax": 100 }, fill);
  const node = el("div", { class: "waiting" },
    el("div", { class: "waiting-head" }, el("span", { class: "spinner", "aria-hidden": "true" }), el("div", {}, stage, time)),
    bar, el("p", { class: "hint" }, note));
  const started = Date.now();
  const tick = () => {
    const seconds = Math.round((Date.now() - started) / 1000), minutes = Math.floor(seconds / 60);
    time.textContent = `已等待 ${minutes ? `${minutes} 分 ` : ""}${seconds % 60} 秒，通常需要 1 到 3 分鐘`;
  };
  tick();
  const timer = setInterval(tick, 1000);
  return {
    node,
    // percent 是 Claude 已寫出的比例；還在閱讀時沒有數字
    update(percent) {
      if (!percent) return;
      stage.textContent = "正在撰寫報告…";
      bar.classList.remove("reading");
      bar.setAttribute("aria-valuenow", percent);
      fill.style.width = `${percent}%`;
    },
    stop() { clearInterval(timer); },
  };
}
