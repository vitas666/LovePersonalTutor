// 首頁的可互動範例。內容都出自 sample/chat.txt 的虛構對話。
import { $, el, linkCitations, SAMPLE } from "./ui.js";

const CHAT = [
  { text: "美術館月底有一個光影展，看起來很有趣", mark: "看起來很有趣",
    note: ["這是一扇門。", "提起一個還沒去的展，常常是想看你有沒有興趣。"] },
  { mine: true, text: "看起來不錯耶" },
  { mine: true, text: "對了，你有看昨天的比賽嗎？", mark: "你有看昨天的比賽嗎？",
    note: ["話題轉走了。", "可以先問：「月底要不要一起去？」"] },
  { text: "沒有耶，我不太看球" },
  { mine: true, text: "我回頭看到你提過光影展，你還想去嗎？", mark: "你還想去嗎？",
    note: ["補得很好！", "六天後還記得，而且直接問，沒有繞圈子。"] },
  { text: "想！我還以為你沒興趣😂", mark: "我還以為你沒興趣",
    note: ["原來對方有在意。", "當時少問一句，兩個人就差點錯過。"] },
];

const ANSWERS = [
  ["誰比較主動？", "你主動開話題 8 次，小晴 6 次；但訊息是小晴比較多，30 則比 24 則。投入差不多，只是方式不同。"],
  ["對方在意什麼？", "不擁擠的地方，以及忙碌時有空間。「我忙的時候會比較慢回，不是不想理你」（11/18 22:33）"],
  ["哪句話可能讓人有壓力？", "一個多小時內傳了三則，最後問「是不是我說錯什麼了」（11/18 20:05），但小晴其實在加班。"],
  ["我做對了什麼？", "隔天關心近況，小晴說「謝謝你還記得」（11/13 12:41）。"],
  ["接下來可以怎麼說？", "小晴說「下次換你選地方」（11/29 21:18）。挑一個假日人少的地方，給兩個時間讓對方選。"],
];

export function buildHome() {
  const note = $("demo-note");
  const bubbles = CHAT.map((m) => {
    const cls = `bubble${m.mine ? " mine" : ""}`;
    if (!m.mark) return el("div", { class: cls }, m.text);
    const [before, after] = m.text.split(m.mark);
    return el("button", { type: "button", class: cls, "aria-pressed": "false", onclick: (e) => pick(e.currentTarget, m) },
      before, el("mark", {}, m.mark), after);
  });
  function pick(button, m) {
    for (const b of bubbles) if (b.tagName === "BUTTON") b.setAttribute("aria-pressed", String(b === button));
    note.replaceChildren(el("b", {}, m.note[0]), m.note[1]);
    // 寬螢幕時，眉批寫在那句話旁邊，但不超出聊天框底部
    const paper = button.closest(".paper"), limit = paper.offsetHeight - note.offsetHeight;
    const beside = button.getBoundingClientRect().top - paper.getBoundingClientRect().top;
    note.style.setProperty("--beside", `${Math.max(0, Math.min(beside, limit))}px`);
  }
  $("demo-chat").replaceChildren(...bubbles);
  // 首頁顯示出來之後才量得到位置
  new ResizeObserver(() => {
    const i = bubbles.findIndex((b) => b.getAttribute("aria-pressed") === "true");
    pick(bubbles[i < 0 ? 2 : i], CHAT[i < 0 ? 2 : i]);
  }).observe($("demo-chat"));

  $("answers").replaceChildren(...ANSWERS.map(([q, a]) => el("div", {}, el("h3", {}, q), el("p", {}, a))));
  linkCitations($("answers"), SAMPLE, "小晴");
}
