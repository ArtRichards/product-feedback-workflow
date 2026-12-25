const $ = (id) => document.getElementById(id);
const drawings = {
  history: "M3 11a9 9 0 1 1 2.4 7M3 4v7h7m2-4v5l3 2",
  mini: "M3 4h18v16H3zM12 12h6v5h-6z",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 3c-1 .4-1 1-1 2M12 17h.01",
  target: "M21 12a9 9 0 1 1-9-9m4 9a4 4 0 1 1-4-4m0 4 6-6m0 0V2l4 4h-4",
  book: "M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14",
  settings:
    "M3 7h3m4 0h11M3 17h11m4 0h3M10 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M18 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6",
  plus: "M12 5v14M5 12h14",
  x: "m6 6 12 12M6 18 18 6",
  refresh: "M3 11a9 9 0 0 1 16-5l2 3m0-6v6h-6m6 4a9 9 0 0 1-16 5l-2-3m0 6v-6h6",
  save: "M3 4a1 1 0 0 1 1-1h12l5 5v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1zM8 3v6h8V3M7 21v-7h10v7",
  arrow: "M4 12h16m-7-7 7 7-7 7",
  stop: "M6 6h12v12H6z",
  pause: "M8 5v14M16 5v14",
  monitor: "M2 4h20v13H2zM8 21h8m-4-4v4",
  mic: "M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0zM5 11a7 7 0 1 0 14 0m-7 7v4m-3 0h6",
  camera: "M2 7h5l2-3h6l2 3h5v13H2zM16 13a4 4 0 1 1-8 0 4 4 0 0 1 8 0",
  ask: "M3 4h18v13H9l-6 4zM8 10h8",
  ear: "M5 10a7 7 0 0 1 14 0c0 5-5 5-5 9s-7 4-7 0M9 10a3 3 0 0 1 6 0c0 3-4 3-4 6",
  check: "M5 12l5 5 10-10",
  copy: "M8 8h13v13H8zM4 16H3V3h13v1",
  edit: "m4 16 13-13 4 4-13 13-5 1zM14 6l4 4",
};
function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg"),
    path = document.createElementNS(ns, "path");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  path.setAttribute("d", drawings[name]);
  svg.append(path);
  return svg;
}
document.querySelectorAll("[data-icon]").forEach((el) => el.prepend(icon(el.dataset.icon)));

function el(tag, text = "", cls = "") {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = text;
  return node;
}
function btn(label, fn, cls = "secondary", symbol = "") {
  const button = el("button", label, cls);
  if (symbol) button.prepend(icon(symbol));
  button.onclick = () => run(fn);
  return button;
}
function options(select, choices, value) {
  select.replaceChildren(...choices.map(([id, label]) => new Option(label, id)));
  select.value = value;
}
function check(parent, label, active, onChange) {
  const item = el("label", "", "check");
  const box = el("input");
  box.type = "checkbox";
  box.checked = active;
  box.onchange = () => onChange(box.checked);
  item.append(box, label);
  parent.append(item);
  return item;
}
function details(label, text) {
  const box = el("details");
  box.append(el("summary", label), el("pre", text));
  return box;
}
function show(id, text) {
  $(id).textContent = text;
  $(id).hidden = !text;
}
function page(id) {
  for (const name of ["prep", "interview", "complete", "library"]) $(name).hidden = name !== id;
  $("history").hidden = id !== "prep";
  window.scrollTo(0, 0);
}
let toastTimer;
function clearToast() {
  clearTimeout(toastTimer);
  show("toast", "");
}
function notify(text) {
  clearTimeout(toastTimer);
  show("toast", text);
  toastTimer = setTimeout(() => show("toast", ""), 4300);
}
function report(error) {
  const id = $("dialog").open ? "modalError" : "banner";
  const reason =
    error.name === "NotAllowedError"
      ? "Permission was declined. Allow capture in Chromium or use a local walkthrough."
      : error.message;
  show(id, reason || "Could not finish this action.");
}
async function run(fn) {
  show("banner", "");
  show("modalError", "");
  try {
    await fn();
  } catch (error) {
    report(error);
  }
}
function modal(title, ...items) {
  $("modalTitle").textContent = title;
  $("body").replaceChildren(...items);
  $("actions").replaceChildren();
  show("modalError", "");
  $("dialog").showModal();
}
const close = () => $("dialog").close();
$("close").onclick = close;
$("help").onclick = () =>
  modal(
    "Using the interviewer",
    el(
      "p",
      "Start in Quiet to think aloud. The interviewer waits for questions or important missing details. Listen only blocks unsolicited replies while notes continue.",
    ),
    el(
      "p",
      "Ask in your own words and the interviewer answers once. If a reply is muted or cut short it stays on screen with a Play button, so nothing is lost. To change the role or how much it speaks, just say so, for example “let’s do a design review” or “just listen for a bit”.",
    ),
    el(
      "p",
      "Privacy pause stops capture, research and new actions. Resume and share a new screen when you’re ready. Pause research keeps the conversation going.",
    ),
    el(
      "p",
      "Local walkthrough uses typed input and local notes. You can try sharing and saving evidence without a provider account.",
    ),
    el(
      "p",
      "Shortcuts during a call — Alt + A to ask, Alt + L to listen, Alt + R to play a muted reply, Alt + P for privacy pause. Press Enter to add a note or Shift + Enter for a new line.",
    ),
  );

const labels = { product: "Product brief", session: "Session brief" };
const sourceNames = {
  baseline: "Product baseline",
  foundations: "Foundations",
  milestones: "Specifications",
  docs: "Documentation",
  tickets: "Prior feedback",
  code: "Source code",
  live: "Live environment",
  memory: "Previous sessions",
};
export {
  $,
  icon,
  el,
  btn,
  options,
  check,
  details,
  show,
  page,
  notify,
  clearToast,
  report,
  run,
  modal,
  close,
  labels,
  sourceNames,
};
