/* keykey Mini App: vanilla JS, no build step. Every request carries Telegram initData; the server checks it. */
"use strict";

const tg = window.Telegram && window.Telegram.WebApp;
const view = document.getElementById("view");
const linkState = document.getElementById("link-state");
let S = null;            // /api/state
let ui = {};             // per-screen UI state (open editors, drafts)
let lastHash = "";

const MODE = {
  work: { word: "Работаю", tab: "Работа" },
  sleep: { word: "Сплю", tab: "Сон" },
  busy: { word: "Занят", tab: "Занят" },
  off: { word: "Молчу", tab: "Выкл" },
};
const TOP = ["home", "autoreply", "contacts", "more"];

/* ───────── small DOM helper: never innerHTML with data ───────── */
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else if (k === "checked") el.checked = !!v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

const chevron = () => {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 8 13"); s.setAttribute("class", "chev"); s.setAttribute("aria-hidden", "true");
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  p.setAttribute("d", "M1.5 1.5 6.5 6.5l-5 5"); s.append(p); return s;
};

/* Telegram HTML from the bot's texts -> safe DOM (whitelist of tags, links only to http(s)/tg) */
const ALLOWED = new Set(["B", "STRONG", "I", "EM", "U", "S", "CODE", "PRE", "A", "BLOCKQUOTE", "BR"]);
function tgHtml(html) {
  const doc = new DOMParser().parseFromString(`<div>${html}</div>`, "text/html");
  const walk = (node) => {
    const out = document.createDocumentFragment();
    for (const n of node.childNodes) {
      if (n.nodeType === Node.TEXT_NODE) { out.append(n.textContent); continue; }
      if (n.nodeType !== Node.ELEMENT_NODE) continue;
      if (!ALLOWED.has(n.tagName)) { out.append(walk(n)); continue; }
      const el = document.createElement(n.tagName.toLowerCase());
      if (n.tagName === "A") {
        const href = n.getAttribute("href") || "";
        if (/^(https?:|tg:)/i.test(href)) {
          el.setAttribute("href", href);
          el.addEventListener("click", (e) => { e.preventDefault(); openLink(href); });
        }
      }
      el.append(walk(n));
      out.append(el);
    }
    return out;
  };
  return h("div", { class: "tg" }, walk(doc.body.firstChild));
}

function openLink(href) {
  if (tg && /^https:\/\/t\.me\//.test(href)) tg.openTelegramLink(href);
  else if (tg && /^https?:/.test(href)) tg.openLink(href);
  else window.location.href = href;
}

/* ───────── server ───────── */
class AuthFail extends Error {}

async function call(path, body) {
  const opts = { headers: { "X-Init-Data": tg ? tg.initData : "" } };
  if (body !== undefined) {
    opts.method = "POST";
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let r;
  try { r = await fetch(path, opts); }
  catch { throw new Error("Нет связи с ботом. Проверь интернет и попробуй ещё раз."); }
  if (r.status === 403) throw new AuthFail();
  let data;
  try { data = await r.json(); } catch { throw new Error(`Сервер ответил ${r.status}. Попробуй ещё раз.`); }
  if (!data.ok) throw new Error(data.error || "Не получилось");
  return data;
}

/* One change: send, refresh the state, redraw, say what happened. */
async function act(name, body, done) {
  try {
    const res = await call(`/api/${name}`, body || {});
    haptic("success");
    await refresh();
    if (res.toast || done) toast(res.toast || done);
    return res;
  } catch (e) {
    fail(e);
    return null;
  }
}

async function refresh() {
  S = await call("/api/state");
  render();
}

function fail(e) {
  if (e instanceof AuthFail) return gate();
  haptic("error");
  toast(e.message, true);
}

/* ───────── feedback ───────── */
let toastTimer;
function toast(text, error = false) {
  const el = document.getElementById("toast");
  el.textContent = text;
  el.classList.toggle("error", error);
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), error ? 4200 : 2200);
}
function haptic(kind) {
  try { tg && tg.HapticFeedback.notificationOccurred(kind); } catch { /* old clients */ }
}
function confirmed(text) {
  return new Promise((resolve) => {
    if (tg && tg.showConfirm && tg.isVersionAtLeast && tg.isVersionAtLeast("6.2")) tg.showConfirm(text, resolve);
    else resolve(window.confirm(text));
  });
}

/* ───────── building blocks ───────── */
function sw(checked, onchange, label) {
  return h("label", { class: "switch" },
    h("input", { type: "checkbox", role: "switch", checked, "aria-label": label,
      onchange: (e) => onchange(e.target.checked) }),
    h("span"));
}
function switchRow(title, sub, checked, onchange) {
  return h("div", { class: "row" },
    h("div", { class: "row-main" }, h("span", { class: "row-title" }, title), sub && h("span", { class: "row-sub" }, sub)),
    sw(checked, onchange, title));
}
function linkRow(href, title, sub, value, cls) {
  return h("a", { class: `row ${cls || ""}`, href },
    h("div", { class: "row-main" }, h("span", { class: "row-title" }, title), sub && h("span", { class: "row-sub" }, sub)),
    value !== undefined && value !== null && h("span", { class: "row-value num" }, value),
    chevron());
}
function buttonRow(title, onclick, cls, sub) {
  return h("button", { class: `row ${cls || ""}`, type: "button", onclick },
    h("div", { class: "row-main" }, h("span", { class: "row-title" }, title), sub && h("span", { class: "row-sub" }, sub)));
}
function btn(text, onclick, cls) {
  return h("button", { class: `btn ${cls || ""}`, type: "button", onclick: async (e) => {
    const b = e.currentTarget; b.classList.add("busy");
    try { await onclick(e); } finally { b.classList.remove("busy"); }
  } }, text);
}
function textarea(value, max, attrs) {
  const counter = h("div", { class: "count num" });
  const ta = h("textarea", { ...attrs, value });
  const upd = () => {
    counter.textContent = `${ta.value.length} / ${max}`;
    const over = ta.value.length > max;
    counter.classList.toggle("over", over);
    ta.setAttribute("aria-invalid", over ? "true" : "false");
  };
  ta.addEventListener("input", upd); upd();
  return { el: h("div", {}, ta, counter), input: ta };
}
function skeleton(n = 3) {
  return [h("div", { class: "skeleton tall" }), ...Array.from({ length: n }, () => h("div", { class: "skeleton" }))];
}
const plural = (n, one, few, many) => {
  const a = Math.abs(n) % 100, b = a % 10;
  return a > 10 && a < 20 ? many : b > 1 && b < 5 ? few : b === 1 ? one : many;
};

/* ───────── screens ───────── */
function screenHome() {
  const st = S.status;
  const how = st.mode_source === "schedule" ? "Включено расписанием" : "Выбрано вручную";
  const mute = !st.autoreply_on && st.mode !== "off" ? " Автоответ выключен." : "";
  const out = [
    h("section", { class: "now", "aria-label": "Режим" },
      h("p", { class: `now-word ${st.mode !== "off" && st.autoreply_on ? "on" : ""}` }, MODE[st.mode].word),
      h("p", { class: "now-how" }, how + "." + mute)),
    h("div", { class: "segmented", role: "group", "aria-label": "Режим автоответчика" },
      Object.keys(MODE).map((m) => h("button", { type: "button", "aria-pressed": String(st.mode === m),
        onclick: () => act("mode", { mode: m }) }, MODE[m].tab))),
    h("h2", {}, "Сейчас"),
    h("div", { class: "group" },
      switchRow("Автоответ", "Отвечать людям, пока ты занят", st.autoreply_on, (v) => act("autoreply", { on: v })),
      switchRow("Не беспокоить", "Один текст каждому, дальше их сообщения удаляются", st.dnd_on,
        (v) => act("dnd", { on: v }))),
  ];
  if (!st.connected) {
    out.push(h("h2", {}, "Бизнес не подключён"),
      h("p", { class: "lede" }, "Настройки → Telegram Business → Чат-боты: добавь этого бота, выбери «Все личные чаты» и дай права отвечать и удалять сообщения."));
  } else {
    const missing = Object.entries({ reply: "отвечать", delete: "удалять свои", delete_all: "удалять любые" })
      .filter(([k]) => !st.rights[k]).map(([, v]) => v);
    if (missing.length) {
      out.push(h("h2", {}, "Не хватает прав"),
        h("p", { class: "lede" }, `Выдай в настройках Telegram Business: ${missing.join(", ")}. Без них часть функций молчит.`));
    }
  }
  out.push(h("h2", {}, S.unanswered.length ? `Ждут ответа: ${S.unanswered.length}` : "Ждут ответа"));
  if (!S.unanswered.length) {
    out.push(h("div", { class: "group" }, h("p", { class: "empty" },
      `Все отвечены. Сюда попадает чат, если человек ждёт дольше ${S.unanswered_hours} ч.`)));
  } else {
    out.push(h("div", { class: "group" }, S.unanswered.map((w) =>
      linkRow(`#contact/${w.id}`, w.name, w.preview, w.waiting))));
  }
  return out;
}

function screenAutoreply() {
  const current = S.status.mode === "off" ? "work" : S.status.mode;
  const out = [
    h("h1", {}, "Автоответ"),
    h("p", { class: "lede" }, "Что получает человек, когда пишет тебе, пока ты занят."),
    h("div", { class: "group" },
      switchRow("Автоответ включён", null, S.status.autoreply_on, (v) => act("autoreply", { on: v }))),
    h("h2", {}, "Текст для каждого режима"),
    h("div", { class: "group" }, S.modes.filter((m) => m.mode !== "off").map((m) => modeRow(m))),
    h("h2", {}, "Меню по цифрам"),
    h("p", { class: "lede" }, "К приветствию добавляется список. Человек пишет цифру и сразу получает ответ или следующее меню, 0 возвращает назад."),
    treeView(current),
    h("div", { class: "add-node" }, btn("Добавить вариант", () => addNode(null), "primary")),
  ];
  if (S.tree.length) {
    out.push(h("h2", {}, "Как увидит человек"), previewBox({ mode: current }, "Привет"));
  }
  out.push(...menuSettings(), ...cooldownBlock(), ...scheduleBlock());
  return out;
}

function modeRow(m) {
  const open = ui.editMode === m.mode;
  const row = h("div", { class: "row" },
    h("button", { class: "row-main", type: "button", style: "background:none;border:0;padding:0;text-align:left;cursor:pointer",
      "aria-expanded": String(open), onclick: () => { ui.editMode = open ? null : m.mode; render(); } },
      h("span", { class: "row-title" }, MODE[m.mode].tab),
      h("span", { class: "row-sub" }, m.text || "Текста нет: в этом режиме бот молчит")),
    sw(m.enabled, (v) => act("reply", { mode: m.mode, enabled: v }), `Отвечать в режиме ${MODE[m.mode].tab}`));
  if (!open) return row;
  const ta = textarea(m.text, 4000, { "aria-label": `Текст: ${MODE[m.mode].tab}` });
  return [row, h("div", { class: "field" }, ta.el,
    h("div", { class: "actions" },
      btn("Отмена", () => { ui.editMode = null; render(); }),
      btn("Сохранить", async () => {
        if (await act("reply", { mode: m.mode, text: ta.input.value }, "Сохранено")) { ui.editMode = null; render(); }
      }, "primary")))];
}

function nodeSub(n) {
  const parts = [];
  if (n.children.length) parts.push(`${n.children.length} ${plural(n.children.length, "вариант", "варианта", "вариантов")} внутри`);
  else if (n.text) parts.push(n.text.replace(/\s+/g, " "));
  else parts.push("Нет текста");
  if (n.media) parts.unshift(MEDIA[n.media] || "медиа");
  return parts.join(", ");
}
const MEDIA = { photo: "фото", video: "видео", animation: "GIF", document: "файл", audio: "аудио",
  voice: "голосовое", video_note: "кружок", sticker: "стикер" };

function branch(nodes, depth) {
  return h("ul", { class: "branch" }, nodes.map((n, i) => h("li", { class: "leaf" },
    h("a", { class: "node", href: `#node/${n.id}` },
      h("span", { class: "digit", "aria-hidden": "true" }, i + 1),
      h("span", { class: "node-main" },
        h("span", { class: "node-title" }, h("span", { class: "visually-hidden" }, `${i + 1}. `), n.title),
        h("span", { class: "node-sub" }, nodeSub(n))),
      chevron()),
    depth < 2 && n.children.length ? branch(n.children, depth + 1) : null)));
}

function treeView(mode) {
  const greeting = (S.modes.find((m) => m.mode === mode) || {}).text || "";
  if (!S.tree.length) {
    return h("div", { class: "tree-root" }, h("b", {}, "Меню пока пустое"),
      "Добавь первый вариант, например «Цены» или «Отзывы». Пока вариантов нет, бот шлёт только приветствие.");
  }
  return h("div", { class: "tree" },
    h("div", { class: "tree-root" }, h("b", {}, `Приветствие режима «${MODE[mode].tab}»`), greeting || "Текста нет"),
    branch(S.tree, 0));
}

function previewBox(body, said) {
  const box = h("div", { class: "chat" }, h("div", { class: "skeleton" }));
  call("/api/tree_preview", body).then((r) => {
    box.replaceChildren(
      h("div", { class: "bubble me" }, said),
      h("div", { class: "bubble", style: "margin-top:8px" },
        r.media && h("span", { class: "media-note" }, `[${MEDIA[r.media] || "медиа"}]`), r.text));
  }).catch(fail);
  return box;
}

function menuSettings() {
  const m = S.menu;
  const timeout = h("input", { type: "number", min: 1, max: 10080, value: m.timeout_min, inputmode: "numeric",
    "aria-label": "Сколько минут помнить, где человек в меню" });
  const fields = { ar_prompt: "Под меню", ar_invalid: "Если цифры нет в меню ({n} — сколько вариантов)",
    ar_nondigit: "Если прислали не цифру", ar_leaf_hint: "Под ответом" };
  const inputs = {};
  return [
    h("h2", {}, "Настройки меню"),
    h("div", { class: "group" },
      h("div", { class: "field" }, h("span", { class: "label" }, "В каких режимах показывать меню"),
        h("div", { class: "chips" }, ["work", "sleep", "busy"].map((mode) => h("button", { type: "button", class: "chip",
          "aria-pressed": String(m.modes.includes(mode)),
          onclick: () => act("menu_settings", { modes: m.modes.includes(mode) ? m.modes.filter((x) => x !== mode) : [...m.modes, mode] }) },
        MODE[mode].tab)))),
      h("div", { class: "field" }, h("label", {}, "Сколько минут помнить, где человек в меню"), timeout),
      Object.entries(fields).map(([k, label]) => {
        inputs[k] = h("input", { type: "text", value: m.texts[k], placeholder: m.defaults[k], maxlength: 1000 });
        return h("div", { class: "field" }, h("label", {}, label), inputs[k]);
      }),
      h("div", { class: "field" }, btn("Сохранить настройки меню", () => act("menu_settings", {
        timeout_min: timeout.value,
        texts: Object.fromEntries(Object.entries(inputs).map(([k, el]) => [k, el.value])),
      }, "Сохранено"), "primary wide"))),
    h("p", { class: "hint" }, "Неверную цифру или текст бот поправит не больше двух раз, потом ждёт молча. Если ты сам написал в чат, меню там замолкает."),
  ];
}

function cooldownBlock() {
  const hours = h("input", { type: "number", min: 0, max: 720, step: "0.5", value: S.cooldown_hours, inputmode: "decimal",
    "aria-label": "Часов между приветствиями" });
  return [
    h("h2", {}, "Как часто здороваться"),
    h("div", { class: "group" }, h("div", { class: "field" },
      h("label", {}, "Не чаще одного приветствия за, часов"),
      h("div", { class: "inline" }, hours, btn("Сохранить", () => act("autoreply", { cooldown_hours: hours.value }, "Сохранено"))))),
    h("p", { class: "hint" }, "0 — отвечать на каждое сообщение. Твоё сообщение в чате запускает отсчёт заново."),
  ];
}

function scheduleBlock() {
  const sel = h("select", { "aria-label": "Режим" }, ["sleep", "work", "busy", "off"].map((m) => h("option", { value: m }, MODE[m].tab)));
  const start = h("input", { type: "time", value: "00:00", "aria-label": "С" });
  const end = h("input", { type: "time", value: "08:00", "aria-label": "До" });
  return [
    h("h2", {}, "Расписание"),
    h("div", { class: "group" },
      switchRow("Включать режимы по времени", `Часовой пояс ${S.schedule.tz}`, S.schedule.enabled,
        (v) => act("schedule", { enabled: v })),
      S.schedule.rules.map((r) => h("div", { class: "row" },
        h("div", { class: "row-main" }, h("span", { class: "row-title" }, MODE[r.mode].tab),
          h("span", { class: "row-sub num" }, `${r.start}–${r.end}`)),
        btn("Удалить", () => act("schedule_delete", { id: r.id }, "Удалено"), "danger"))),
      h("div", { class: "field" }, h("span", { class: "label" }, "Новое окно"),
        h("div", { class: "inline" }, sel, start, end),
        h("div", { class: "actions" }, btn("Добавить окно", () =>
          act("schedule_add", { mode: sel.value, start: start.value, end: end.value }, "Окно добавлено"), "primary")))),
    h("p", { class: "hint" }, "Ручной выбор режима действует до начала следующего окна."),
  ];
}

async function addNode(parentId) {
  const res = await act("tree_add", { parent_id: parentId, title: "Новый вариант", text: "" });
  if (res) { ui.focusTitle = true; location.hash = `node/${res.id}`; }
}

function findNode(id, nodes = S.tree, path = []) {
  for (const [i, n] of nodes.entries()) {
    if (n.id === id) return { node: n, path, index: i, siblings: nodes };
    const found = findNode(id, n.children, [...path, n]);
    if (found) return found;
  }
  return null;
}

function screenNode(id) {
  const found = findNode(id);
  if (!found) return [h("h1", {}, "Вариант удалён"), h("p", { class: "lede" }, "Его уже нет в меню."),
    h("a", { class: "btn", href: "#autoreply" }, "К меню")];
  const { node, path, index, siblings } = found;
  const title = h("input", { type: "text", value: node.title, maxlength: 100, "aria-label": "Название в меню" });
  const text = textarea(node.text, 4000, { "aria-label": "Текст ответа",
    placeholder: node.children.length ? "Текст над списком вариантов" : "Что получит человек, например: «Скинь 50 звёзд на @…»" });
  if (ui.focusTitle) { ui.focusTitle = false; setTimeout(() => { title.focus(); title.select(); }, 50); }
  const digits = [...path.map((p) => findNode(p.id).index + 1), index + 1];
  return [
    h("p", { class: "hint", style: "margin-top:18px" },
      h("a", { href: "#autoreply" }, "Меню"), path.map((p) => [" › ", h("a", { href: `#node/${p.id}` }, p.title)])),
    h("h1", {}, node.title),
    h("p", { class: "lede" }, digits.length > 1
      ? `Человек пишет ${digits.slice(0, -1).join(", потом ")}, потом ${digits[digits.length - 1]}`
      : `Человек пишет ${digits[0]}`),
    h("div", { class: "group" },
      h("div", { class: "field" }, h("label", {}, "Название в меню"), title),
      h("div", { class: "field" }, h("label", {}, node.children.length ? "Текст над вариантами" : "Ответ"), text.el),
      h("div", { class: "field" }, btn("Сохранить", () => act("tree_update", { id: node.id, title: title.value, text: text.input.value }, "Сохранено"), "primary wide"))),
    h("h2", {}, "Медиа к ответу"),
    h("div", { class: "group" }, node.media
      ? h("div", { class: "row" }, h("div", { class: "row-main" }, h("span", { class: "row-title" }, `Прикреплено: ${MEDIA[node.media] || "медиа"}`)),
          btn("Убрать", () => act("tree_media_clear", { id: node.id }, "Медиа убрано"), "danger"))
      : null,
      h("div", { class: "field" },
        S.menu.waiting_media === node.id
          ? h("p", { class: "lede", style: "margin:0 0 10px" }, "Жду файл в чате с ботом, 10 минут.")
          : null,
        h("div", { class: "actions", style: "margin:0" },
          btn(node.media ? "Заменить" : "Прикрепить", async () => {
            if (await act("tree_media_wait", { id: node.id })) {
              toast("Пришли фото, видео или файл боту в чат");
              if (tg && await confirmed("Перейти в чат с ботом, чтобы отправить файл?")) tg.close();
            }
          })))),
    h("h2", {}, node.children.length ? "Варианты внутри" : "Вложенное меню"),
    node.children.length
      ? h("div", { class: "tree" }, branch(node.children, 1))
      : h("p", { class: "lede" }, "Добавь варианты, и вместо ответа человек получит следующее меню."),
    h("div", { class: "add-node" }, btn("Добавить вариант внутрь", () => addNode(node.id))),
    h("h2", {}, "Как увидит человек"),
    previewBox({ node_id: node.id }, String(index + 1)),
    h("h2", {}, "Порядок"),
    h("div", { class: "actions" },
      h("button", { class: "btn", type: "button", disabled: index === 0, onclick: () => act("tree_move", { id: node.id, delta: -1 }) }, "Выше"),
      h("button", { class: "btn", type: "button", disabled: index === siblings.length - 1,
        onclick: () => act("tree_move", { id: node.id, delta: 1 }) }, "Ниже")),
    h("div", { class: "group", style: "margin-top:24px" }, buttonRow("Удалить вариант", async () => {
      const inner = node.children.length ? " и всё, что внутри" : "";
      if (await confirmed(`Удалить «${node.title}»${inner}?`)) {
        if (await act("tree_delete", { id: node.id }, "Вариант удалён")) location.hash = path.length ? `node/${path[path.length - 1].id}` : "autoreply";
      }
    }, "danger")),
  ].filter(Boolean);
}

function screenContacts() {
  const q = h("input", { type: "search", placeholder: "Имя, @ник или ID", value: ui.q || "", "aria-label": "Поиск контакта",
    oninput: (e) => { ui.q = e.target.value; clearTimeout(ui.qTimer); ui.qTimer = setTimeout(load, 250); } });
  const list = h("div", { class: "group" }, skeleton(2));
  async function load() {
    try {
      const r = await call("/api/contacts", { q: ui.q || "" });
      list.replaceChildren(...(r.items.length
        ? r.items.map((c) => linkRow(`#contact/${c.id}`, c.name, [c.username && `@${c.username}`, c.tags].filter(Boolean).join(", ")))
        : [h("p", { class: "empty" }, ui.q ? "Никого не нашёл. Ищи по имени, @нику или числовому ID." : "Контакты появятся, когда тебе напишут.")]));
    } catch (e) { fail(e); }
  }
  load();
  return [h("h1", {}, "Контакты"), h("div", { style: "margin:12px 0" }, q), list,
    h("p", { class: "hint" }, "Последние 30 собеседников. Метки, заметки, бэкап и экспорт — в карточке.")];
}

function screenContact(id) {
  const box = h("div", {}, skeleton(4));
  call("/api/contact", { id }).then((c) => box.replaceChildren(...contactBody(c))).catch(fail);
  return [box];
}

function contactBody(c) {
  const note = textarea("", 2000, { placeholder: "Например: должен 500, перезвонить в пятницу", "aria-label": "Заметка" });
  const label = h("input", { type: "text", placeholder: "клиент", maxlength: 32, "aria-label": "Новая метка" });
  const change = (name, body, done) => act(name, { id: c.id, ...body }, done);  // act() redraws the card
  const info = h("div", {});
  return [
    h("h1", {}, c.name),
    c.username && h("p", { class: "lede" }, `@${c.username}`),
    c.username && h("div", { class: "actions" }, btn("Написать", () => openLink(`https://t.me/${c.username}`), "primary")),
    h("div", { style: "margin-top:14px" }, tgHtml(c.card)),
    h("h2", {}, "Как бот с ним обходится"),
    h("div", { class: "group" },
      S.tags.map((t) => switchRow(t.label, t.hint, c.tags.includes(t.tag), (v) => change("contact_tag", { tag: t.tag, on: v }))),
      switchRow("Чёрный список", "Бот никогда не отвечает этому человеку", c.blocked,
        (v) => change("contact_block", { on: v }))),
    h("h2", {}, "Свои метки"),
    h("div", { class: "chips" }, c.labels.map((l) => h("button", { type: "button", class: "chip", "aria-pressed": "true",
      "aria-label": `Снять метку ${l}`, onclick: () => change("contact_tag", { tag: l, on: false }, "Метка снята") }, `#${l}  ×`))),
    h("div", { class: "inline", style: "margin-top:10px" }, label,
      btn("Добавить", () => change("contact_tag", { tag: label.value, on: true }, "Метка добавлена"))),
    h("h2", {}, "Заметка"),
    note.el,
    h("div", { class: "actions" }, btn("Добавить заметку", () => change("contact_note", { text: note.input.value }, "Заметка добавлена"), "primary")),
    h("h2", {}, "Архив"),
    h("div", { class: "group" },
      switchRow("Бэкап чата", c.backup_count ? `Сохранено сообщений: ${c.backup_count}` : "Копирует переписку с фото и правками",
        c.backup_on, (v) => change("contact_backup", { on: v }, v ? "Бэкап включён" : "Бэкап выключен, сохранённое осталось")),
      c.backup_count ? buttonRow("Прислать бэкап в чат", () => act("contact_backup_send", { id: c.id })) : null,
      h("div", { class: "field" }, h("span", { class: "label" }, "Экспорт переписки в чат с ботом"),
        h("div", { class: "actions", style: "margin:0" }, ["txt", "json", "html"].map((f) =>
          btn(f.toUpperCase(), () => act("contact_export", { id: c.id, fmt: f })))))),
    h("h2", {}, "Ещё"),
    h("div", { class: "group" },
      buttonRow("Переслать контакт мне", () => act("contact_share", { id: c.id })),
      buttonRow("Всё, что известно о человеке", async () => {
        try { const r = await call("/api/contact_info", { id: c.id }); info.replaceChildren(h("div", { style: "margin-top:12px" }, tgHtml(r.html))); }
        catch (e) { fail(e); }
      }),
      buttonRow("Сбросить метки и заметки", async () => {
        if (await confirmed(`Снять все метки и удалить заметки ${c.name}?`)) await change("contact_reset", {}, "Сброшено");
      }, "danger")),
    info,
  ];
}

function screenMore() {
  return [
    h("h1", {}, "Ещё"),
    h("div", { class: "group", style: "margin-top:14px" },
      linkRow("#dnd", "Не беспокоить", null, S.dnd.on ? "вкл" : "выкл"),
      linkRow("#templates", "Заготовки текстов", null, S.templates.length || null),
      linkRow("#reminders", "Напоминания", null, S.reminders.length || null),
      linkRow("#stats", "Статистика"),
      linkRow("#settings", "Настройки и уведомления"),
      linkRow("#guide", "Гайд по командам")),
    h("p", { class: "hint" }, "Команды в чатах (.мут, .инфо, .спам и другие) работают как раньше: все они в гайде."),
  ];
}

function screenDnd() {
  const ta = textarea(S.dnd.text, 1000, { "aria-label": "Текст для «не беспокоить»" });
  return [
    h("h1", {}, "Не беспокоить"),
    h("p", { class: "lede" }, "Каждый, кто напишет, один раз получит этот текст. Всё, что он пришлёт после, бот удаляет, копии остаются в архиве. Напишешь человеку сам — его перестанут удалять."),
    h("div", { class: "group" }, switchRow("Включено", null, S.dnd.on, (v) => act("dnd", { on: v }))),
    h("h2", {}, "Текст"),
    ta.el,
    h("div", { class: "actions" }, btn("Сохранить текст", () => act("dnd", { text: ta.input.value }, "Сохранено"), "primary")),
    h("h2", {}, "Кого пропускать"),
    h("div", { class: "group" }, S.dnd.passed.length
      ? S.dnd.passed.map((p) => h("div", { class: "row" },
        h("a", { class: "row-main", href: `#contact/${p.id}`, style: "text-decoration:none" }, h("span", { class: "row-title" }, p.name)),
        btn("Убрать", () => act("contact_tag", { id: p.id, tag: "pass", on: false }, "Больше не пропускаю"))))
      : h("p", { class: "empty" }, "Никого. Вип и чёрный список пропускаются всегда.")),
    h("p", { class: "hint" }, "Добавить: в карточке контакта включи «Пропускать» или напиши .пропускать в чате с человеком."),
  ];
}

function screenTemplates() {
  const out = [h("h1", {}, "Заготовки"),
    h("p", { class: "lede" }, "В любом чате напиши .название — бот удалит команду и отправит текст от твоего имени.")];
  const editor = (t) => {
    const name = h("input", { type: "text", value: t ? t.name : "", placeholder: "цены", maxlength: 32, "aria-label": "Название" });
    const ta = textarea(t ? t.text : "", 4000, { "aria-label": "Текст заготовки" });
    return h("div", { class: "group" },
      h("div", { class: "field" }, h("label", {}, "Название, одним словом"), name),
      h("div", { class: "field" }, h("label", {}, "Текст"), ta.el),
      h("div", { class: "field" }, h("div", { class: "actions", style: "margin:0" },
        t && btn("Удалить", async () => {
          if (await confirmed(`Удалить заготовку .${t.name}?`) && await act("template_delete", { id: t.id }, "Удалено")) { ui.tpl = null; render(); }
        }, "danger"),
        btn("Отмена", () => { ui.tpl = null; render(); }),
        btn("Сохранить", async () => {
          if (await act("template_save", { id: t ? t.id : null, name: name.value, text: ta.input.value }, "Сохранено")) { ui.tpl = null; render(); }
        }, "primary"))));
  };
  if (ui.tpl === "new") out.push(editor(null));
  else out.push(h("div", { class: "actions" }, btn("Новая заготовка", () => { ui.tpl = "new"; render(); }, "primary")));
  out.push(h("div", { class: "group", style: "margin-top:16px" }, S.templates.length
    ? S.templates.map((t) => ui.tpl === t.id ? editor(t)
      : buttonRow(`.${t.name}`, () => { ui.tpl = t.id; render(); }, "", t.text))
    : h("p", { class: "empty" }, "Пока пусто. Сохрани ответ, который пишешь чаще всего.")));
  return out;
}

function screenReminders() {
  const input = h("input", { type: "text", placeholder: "30м позвонить маме", maxlength: 600, "aria-label": "Когда и о чём напомнить",
    onkeydown: (e) => { if (e.key === "Enter") add(); } });
  const add = async () => { if (await act("reminder_add", { text: input.value }, "Напомню")) input.value = ""; };
  return [
    h("h1", {}, "Напоминания"),
    h("p", { class: "lede" }, "Бот пришлёт сообщение в чат с ним в нужное время."),
    h("div", { class: "inline" }, input, btn("Добавить", add, "primary")),
    h("p", { class: "hint" }, "Время: 10м, 2ч, 1д, 18:30, завтра 9:00, 25.12 10:00. В чате с человеком: .напомни 2ч перезвонить."),
    h("div", { class: "group", style: "margin-top:16px" }, S.reminders.length
      ? S.reminders.map((r) => h("div", { class: "row" },
        h("div", { class: "row-main" }, h("span", { class: "row-title num" }, r.due),
          h("span", { class: "row-sub" }, [r.chat, r.text].filter(Boolean).join(": "))),
        btn("Удалить", () => act("reminder_delete", { id: r.id }, "Удалено"), "danger")))
      : h("p", { class: "empty" }, "Ничего не запланировано.")),
  ];
}

function screenStats() {
  const period = ui.period || "today";
  const box = h("div", { style: "margin-top:14px" }, h("div", { class: "skeleton tall" }));
  call("/api/stats", { period }).then((r) => box.replaceChildren(tgHtml(r.html))).catch(fail);
  const names = { today: "Сегодня", week: "Неделя", month: "Месяц", all: "Всё" };
  return [h("h1", {}, "Статистика"),
    h("div", { class: "segmented small", role: "group", "aria-label": "Период", style: "margin-top:12px" },
      Object.entries(names).map(([k, v]) => h("button", { type: "button", "aria-pressed": String(k === period),
        onclick: () => { ui.period = k; render(); } }, v))),
    box];
}

function screenSettings() {
  const st = S.settings;
  const field = (key, label, value, attrs, hint) => {
    const input = h("input", { type: "text", value, ...attrs, "aria-label": label });
    return h("div", { class: "field" }, h("label", {}, label),
      h("div", { class: "inline" }, input, btn("Сохранить", () => act("setting", { key, value: input.value }, "Сохранено"))),
      hint && h("p", { class: "hint", style: "margin-top:6px" }, hint));
  };
  const hours = h("input", { type: "number", min: 1, max: 168, value: S.unanswered_hours, inputmode: "decimal", "aria-label": "Порог в часах" });
  const NOTIFY = { "deleted0": "Собеседник удалил сообщение", "edited0": "Собеседник изменил сообщение",
    "deleted1": "Я удалил своё сообщение", "edited1": "Я изменил своё сообщение" };
  return [
    h("h1", {}, "Настройки"),
    h("h2", {}, "Уведомления"),
    h("div", { class: "group" }, S.notify.map((n) => switchRow(NOTIFY[n.event + (n.own ? 1 : 0)], null, n.on,
      (v) => act("notify", { event: n.event, own: n.own, on: v })))),
    h("h2", {}, "Ждут ответа и дайджест"),
    h("div", { class: "group" },
      h("div", { class: "field" }, h("label", {}, "Считать чат неотвеченным через, часов"),
        h("div", { class: "inline" }, hours, btn("Сохранить", () => act("unanswered_hours", { hours: hours.value }, "Сохранено")))),
      field("digest", "Время дайджеста", st.digest, { inputmode: "numeric" }, "Через запятую, например 09:00, 21:00")),
    h("h2", {}, "Архив и команды"),
    h("div", { class: "group" },
      field("cache", "Хранить архив, дней", st.cache, { inputmode: "numeric" }),
      field("spam", "Лимит .спам", st.spam, { inputmode: "numeric" }, "0 — без лимита"),
      field("spam_delay", "Пауза между копиями .спам, секунд", st.spam_delay, { inputmode: "decimal" }),
      field("tz", "Часовой пояс", st.tz, {}, "Например Europe/Kiev")),
    h("h2", {}, "Копия базы"),
    h("div", { class: "group" },
      switchRow("Присылать каждый день", `В ${st.backup_time}, файлом в чат с ботом`, st.backup_auto,
        (v) => act("db_backup_auto", { on: v })),
      buttonRow("Прислать копию сейчас", () => act("db_backup_now", {}))),
    h("h2", {}, "Чёрный список"),
    h("div", { class: "group" }, S.blacklist.length
      ? S.blacklist.map((b) => h("div", { class: "row" },
        h("a", { class: "row-main", href: `#contact/${b.id}`, style: "text-decoration:none" }, h("span", { class: "row-title" }, b.name)),
        btn("Убрать", () => act("contact_block", { id: b.id, on: false }, "Убран из чёрного списка"))))
      : h("p", { class: "empty" }, "Пусто. Добавить можно в карточке контакта.")),
  ];
}

function screenGuide(page) {
  const box = h("div", {}, h("div", { class: "skeleton tall" }));
  call("/api/guide", { page: page || "" }).then((r) => {
    const keys = r.pages.map((p) => p.key);
    const i = keys.indexOf(page);
    box.replaceChildren(
      page ? tgHtml(r.html) : h("div", { class: "group" },
        buttonRow("Все команды одним списком", () => { location.hash = "guide/short"; }),
        r.pages.map((p) => linkRow(`#guide/${p.key}`, p.title))),
      page && h("div", { class: "actions" },
        i > 0 && h("a", { class: "btn", href: `#guide/${keys[i - 1]}` }, "Предыдущий раздел"),
        i >= 0 && i < keys.length - 1 && h("a", { class: "btn", href: `#guide/${keys[i + 1]}` }, "Следующий раздел"),
        h("a", { class: "btn", href: "#guide" }, "Все разделы")));
  }).catch(fail);
  return [h("h1", {}, "Гайд"), h("div", { style: "margin-top:12px" }, box)];
}

function gate() {
  document.querySelector(".tabs").hidden = true;
  linkState.textContent = "";
  view.replaceChildren(h("section", { class: "gate" },
    h("h1", {}, "Это приложение владельца keykey"),
    h("p", { class: "lede" }, tg && tg.initData
      ? "Открыть его может только владелец бота."
      : "Открой его кнопкой «Открыть keykey» в чате с ботом в Telegram.")));
}

/* ───────── router ───────── */
const ROUTES = {
  home: screenHome, autoreply: screenAutoreply, contacts: screenContacts, more: screenMore,
  dnd: screenDnd, templates: screenTemplates, reminders: screenReminders, stats: screenStats,
  settings: screenSettings,
  node: (a) => screenNode(Number(a)), contact: (a) => screenContact(Number(a)), guide: (a) => screenGuide(a),
};
const PARENT = { node: "autoreply", contact: "contacts", dnd: "more", templates: "more", reminders: "more",
  stats: "more", settings: "more", guide: "more" };

function route() {
  const [name, arg] = (location.hash.replace(/^#\/?/, "") || "home").split("/");
  return ROUTES[name] ? { name, arg } : { name: "home" };
}

function render() {
  if (!S) return;
  const { name, arg } = route();
  const hash = location.hash;
  const same = hash === lastHash;
  const y = window.scrollY;
  if (!same) ui = { q: ui.q, period: ui.period, focusTitle: ui.focusTitle };
  lastHash = hash;

  view.replaceChildren(...[ROUTES[name](arg)].flat(Infinity).filter(Boolean));
  if (same) window.scrollTo(0, y); else { window.scrollTo(0, 0); view.focus({ preventScroll: true }); }

  const tab = TOP.includes(name) ? name : PARENT[name];
  for (const a of document.querySelectorAll(".tabs a")) {
    if (a.dataset.tab === tab) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  }
  const st = S.status;
  const lacking = st.connected && Object.values(st.rights).some((v) => !v);
  linkState.textContent = !st.connected ? "Бизнес не подключён" : lacking ? "Не хватает прав" : "Бизнес подключён";
  linkState.classList.toggle("warn", !st.connected || lacking);
  if (tg && tg.BackButton) { if (TOP.includes(name)) tg.BackButton.hide(); else tg.BackButton.show(); }
}

window.addEventListener("hashchange", render);

async function boot() {
  if (tg) {
    tg.ready();
    tg.expand();
    try { tg.setHeaderColor("#0F1014"); tg.setBackgroundColor("#0F1014"); tg.setBottomBarColor && tg.setBottomBarColor("#0F1014"); } catch { /* old clients */ }
    tg.BackButton.onClick(() => {
      const { name } = route();
      const found = name === "node" && findNode(Number(route().arg));
      location.hash = found && found.path.length ? `node/${found.path[found.path.length - 1].id}` : (PARENT[name] || "home");
    });
  }
  view.replaceChildren(...skeleton(4));
  try { await refresh(); } catch (e) { fail(e); }
}

document.addEventListener("visibilitychange", () => { if (!document.hidden && S) refresh().catch(fail); });
boot();
