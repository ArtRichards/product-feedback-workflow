import { Media } from "./media.js";
import {
  $,
  icon,
  el,
  btn,
  options,
  show,
  page,
  notify,
  clearToast,
  run,
  close,
  sourceNames,
} from "./ui.js";
import { send, rpc, listen } from "./channel.js";
import { initialise, routing, busy, loading, choices, readyToStart } from "./setup.js";
import { setActivity, addStill, addTranscript } from "./activity.js";
import { progress, setTools, privacy, endMenu } from "./investigations.js";
import { wrapup } from "./history.js";

let call,
  live = false,
  speaking = false,
  offset = 0,
  askTimer,
  startTime = 0;
const media = new Media(send, notify, sync, held);
listen(media, eventReceived);

async function eventReceived(msg) {
  switch (msg.type) {
    case "hello":
      return initialise(msg);
    case "restored":
      offset = msg.elapsed.split(":").reduce((n, part) => n * 60 + Number(part), 0) * 1000;
      msg.transcript.forEach(addTranscript);
      break;
    case "tools":
      setTools(msg.tools);
      break;
    case "investigations":
      progress(msg.data);
      break;
    case "error":
    case "notice":
      show("banner", msg.message);
      break;
    case "answer":
      return media.answer(msg.sdp);
    case "reconfigure":
      $("reconfigure").hidden = false;
      break;
    case "state":
      updateCall(msg);
      break;
    case "permission":
      media.permit(msg.id, msg.held, msg.reason === "replay", msg.reply_id);
      if (msg.reason === "ask") armAsk();
      break;
    case "muted":
      if (msg.reply_id != null && msg.reply_id === media.replyId) held("muted", msg.text);
      break;
    case "hint":
      notify(msg.message);
      break;
    case "interrupt":
      media.interrupt(msg.id);
      disarmAsk();
      sync(false);
      break;
    case "capture":
      send({ type: "still", request_id: msg.request_id, data: media.capture("image/png") });
      break;
    case "still":
      addStill(msg.filename);
      notify("Still saved in frames/");
      break;
    case "caption":
      $("caption").textContent = msg.text;
      break;
    case "transcript":
      addTranscript(msg);
      break;
    case "finished":
      complete(msg.files);
      break;
  }
}

for (const name of ["mode", "frequency"])
  $(name).onchange = () => {
    if (!live) {
      routing();
      return;
    }
    if (name === "frequency") {
      media.interrupt(media.gateID);
      media.configure($("frequency").value);
    }
    send({ type: "policy", mode: $("mode").value, frequency: $("frequency").value });
  };

async function start(resume = false) {
  if (busy) return;
  loading(true);
  show("banner", "");
  try {
    if (!resume && !(await readyToStart())) return;
    const selected = choices();
    const offer = await media.prepare(selected.provider, selected.frequency);
    if (resume) {
      await rpc("reconnect", { offer });
    } else {
      clearToast();
      $("caption").textContent = "Ready when you are.";
      $("text").value = "";
      $("liveRouting").textContent = $("routing").textContent;
      await rpc("start", { ...selected, offer });
    }
  } catch (error) {
    media.stop();
    throw error;
  } finally {
    loading(false);
  }
}
$("start").onclick = () => run(() => start());
$("applySettings").onclick = () =>
  run(async () => {
    media.stop();
    await rpc("reset_provider");
    await start(true);
  });
$("retry").onclick = () => run(() => start(true));
function clock() {
  const n = Math.max(0, Math.floor((Date.now() - startTime) / 1000));
  $("elapsed").textContent = [Math.floor(n / 3600), Math.floor(n / 60) % 60, n % 60]
    .map((v) => String(v).padStart(2, "0"))
    .join(":");
}
setInterval(() => {
  if (live) {
    clock();
    syncMini();
  }
}, 1000);
function updateCall(state) {
  call = state;
  if (!live) {
    live = true;
    startTime = Date.now() - offset;
    $("controlsLive").append($("controls"));
    $("mini").hidden = !("documentPictureInPicture" in window);
    options(
      $("queryScope"),
      [
        ["all", "All selected sources"],
        ...state.context_stats.selected_scopes.map((k) => [k, sourceNames[k]]),
        ...(choices().investigations.memory ? [["memory", "Previous sessions"]] : []),
        ...(choices().investigations.groups.length ? [["live", "Live environment"]] : []),
      ],
      "all",
    );
    page("interview");
    clock();
  }
  $("callProduct").textContent =
    state.product + " · " + (state.protocol === "local" ? "Local walkthrough" : state.model);
  $("focus").textContent =
    state.memory.focus || $("objective").value.trim() || "Product walkthrough";
  $("mode").value = state.settings.mode;
  $("frequency").value = state.settings.frequency;
  if (state.status === "connected") {
    media.active = true;
    media.configure(state.settings.frequency);
  } else if (state.status === "saving") {
    // The operator may have ended capture from another terminal.
    media.stopCapture();
    speaking = false;
  } else if (["disconnected", "paused", "finished"].includes(state.status)) {
    media.stop();
    speaking = false;
  }
  sync();
  privacy(state.status === "paused");
  setActivity(state);
}
function rename(id, name, symbol) {
  const button = $(id);
  if (button.textContent !== name) button.replaceChildren(icon(symbol), name);
}
function sync(active) {
  if (!call || !live) return;
  if (typeof active === "boolean") {
    speaking = active;
    if (active) clearHeld();
    else disarmAsk();
  }
  const status = call.status,
    ready = status === "connected",
    paused = status === "paused",
    local = call.protocol === "local";
  if (paused && $("dialog").open) close();
  const label = {
    connecting: "Connecting",
    connected: local
      ? "Recording notes"
      : speaking
        ? "Speaking"
        : media.muted
          ? "Mic muted"
          : "Listening",
    disconnected: "Disconnected",
    paused: "Private",
    saving: "Saving…",
    finished: "Saved",
  };
  $("status").textContent = label[status];
  if (!ready) {
    $("reconfigure").hidden = true;
    if (!$("muted").hidden) clearHeld();
  }
  $("status").className = "status " + (ready ? "ready" : paused ? "paused" : "");
  $("screen").hidden = !media.sharing;
  $("placeholder").hidden = media.sharing;
  $("screenTitle").textContent = paused
    ? "Capture paused"
    : ready
      ? "No screen shared"
      : label[status];
  $("screenHint").textContent = paused
    ? "Resume to reconnect and share a new screen."
    : ready
      ? "Share a tab, window or display when you’re ready."
      : "";
  if (!ready) $("caption").textContent = paused ? "Microphone and screen sharing are off." : "";
  $("meter").hidden = local;
  $("meter").parentElement.hidden = local;
  $("mic").hidden = $("ask").hidden = $("listen").hidden = $("controlsLive").hidden = local;
  $("pause").hidden = ["disconnected", "saving", "finished"].includes(status);
  $("retry").hidden = status !== "disconnected";
  $("finish").disabled = status === "saving" || status === "finished";
  $("endMenu").disabled = $("finish").disabled;
  $("stopNow").disabled = status === "finished";
  for (const id of ["ask", "listen", "share", "mic"]) $(id).disabled = !ready;
  $("still").disabled = !media.sharing || !ready;
  $("listen").setAttribute("aria-pressed", String(call.settings.frequency === "listen"));
  rename("pause", paused ? "Resume" : "Privacy pause", paused ? "arrow" : "pause");
  rename("share", media.sharing ? "Stop sharing" : "Share screen", "monitor");
  rename("mic", media.muted ? "Unmute" : "Mute", "mic");
  syncMini();
}
// The Play button always refers to the same buffer as its caption.
let heldTimer, heldId;
function held(kind, text) {
  if (!live || call?.status !== "connected") return;
  if (kind === "new") return clearHeld();
  heldId = media.replyId;
  if (text) $("muted").dataset.text = text;
  const words = $("muted").dataset.text;
  $("mutedText").textContent =
    (kind === "interrupted" ? "Reply interrupted" : "Reply muted") + (words ? " · " + words : "");
  $("replay").textContent = kind === "interrupted" ? "Play again" : "Play reply";
  $("muted").hidden = $("replay").hidden = false;
  clearTimeout(heldTimer);
  heldTimer = setTimeout(clearHeld, 45000);
  syncMini();
}
function clearHeld() {
  clearTimeout(heldTimer);
  heldId = null;
  $("muted").hidden = $("replay").hidden = true;
  delete $("muted").dataset.text;
  syncMini();
}
$("replay").onclick = () => {
  if (heldId != null) send({ type: "replay", reply_id: heldId });
  clearHeld();
};
function armAsk() {
  clearTimeout(askTimer);
  $("ask").setAttribute("aria-pressed", "true");
  rename("ask", "Ask now", "ask");
  askTimer = setTimeout(disarmAsk, 20000);
}
function disarmAsk() {
  clearTimeout(askTimer);
  $("ask").setAttribute("aria-pressed", "false");
  rename("ask", "Ask", "ask");
}
$("ask").onclick = () => {
  if ($("ask").getAttribute("aria-pressed") !== "true")
    notify("Ask your question aloud. One reply is enabled.");
  send({ type: "ask" });
};
$("listen").onclick = () => {
  const select = $("frequency");
  select.value = select.value === "listen" ? call.resume_frequency : "listen";
  select.onchange();
};
$("mic").onclick = () => media.mute();
$("still").onclick = () => send({ type: "snapshot" });
$("share").onclick = () =>
  run(async () => {
    $("share").disabled = true;
    try {
      await media.toggleShare();
    } finally {
      sync();
    }
  });
$("pause").onclick = () =>
  run(async () => {
    if (call.status === "paused") return start(true);
    media.stop();
    $("pause").disabled = true;
    try {
      await rpc("pause");
    } finally {
      $("pause").disabled = false;
    }
  });
function end(mode) {
  return run(async () => {
    media.stopCapture();
    $("finish").disabled = $("endMenu").disabled = true;
    if (mode === "now") $("stopNow").disabled = true;
    await rpc("finish", { mode });
  });
}
$("endMenu").onclick = () => endMenu(end);
$("finish").onclick = () => end("graceful");
$("stopNow").title = "Cancel immediately without a new report";
$("stopNow").onclick = () => end("now");
document.addEventListener("keydown", (event) => {
  if (!live || !event.altKey || event.repeat || $("dialog").open) return;
  const id = { a: "ask", p: "pause", l: "listen", r: "replay" }[event.key.toLowerCase()];
  if (id && !$(id).hidden) {
    event.preventDefault();
    $(id).click();
  }
});

function complete(files) {
  live = false;
  mini?.close();
  media.stop();
  close();
  page("complete");
  clearToast();
  const count = (n, label) => n + " " + label + (n === 1 ? "" : "s");
  $("summary").textContent =
    count(call.notes.length, "note") +
    " · " +
    count(call.decisions.length, "decision") +
    " · " +
    $("elapsed").textContent;
  show("limitations", call.limitations.join("\n"));
  $("directory").textContent = call.output_dir;
  if (files.session_id) run(() => wrapup(files.session_id));
  const copy = (text) =>
    run(async () => {
      await navigator.clipboard.writeText(text);
      notify("Copied.");
    });
  $("copyPath").onclick = () => copy(call.output_dir);
  $("handoff").onclick = () =>
    copy(
      "Use $product-feedback-workflow to analyse the saved live interview in " +
        call.output_dir +
        ". Review " +
        files.observations +
        ", the transcript, decisions, exclusions and relevant frames. Preserve source times and distinguish reported feedback from suggestions. Write a single Markdown product-feedback report.",
    );
}
$("another").onclick = () => location.reload();

let mini;
function syncMini() {
  if (!mini || mini.closed || !call) return;
  const doc = mini.document,
    find = (id) => doc.getElementById(id);
  if (!find("counts")) return;
  find("timer").textContent = $("elapsed").textContent;
  find("miniStatus").textContent = $("status").textContent;
  find("miniStatus").className = $("status").className;
  find("counts").textContent =
    $("noteCount").textContent + " notes · " + $("qCount").textContent + " open questions";
  for (const action of doc.querySelectorAll("button")) {
    const original = $(action.dataset.control);
    action.textContent = original.textContent;
    action.disabled = original.disabled;
    action.hidden = original.hidden;
    action.className = original.className;
    action.setAttribute("aria-pressed", original.getAttribute("aria-pressed") || "false");
  }
}
$("mini").onclick = () =>
  run(async () => {
    if (mini && !mini.closed) {
      mini.close();
      return;
    }
    mini = await window.documentPictureInPicture.requestWindow({ width: 380, height: 250 });
    const doc = mini.document;
    doc.head.append(document.querySelector("link[rel=stylesheet]").cloneNode());
    doc.body.className = "mini";
    const top = el("div", "", "row"),
      status = el("span"),
      timer = el("time"),
      counts = el("p");
    status.id = "miniStatus";
    timer.id = "timer";
    counts.id = "counts";
    top.append(status, timer);
    doc.body.append(top, counts);
    for (const ids of [
      ["mic", "still", "endMenu"],
      ["ask", "listen", "pause", "retry"],
      ["replay", "stopNow"],
    ]) {
      const bar = el("div", "", "bar");
      for (const id of ids) {
        const button = btn($(id).textContent, () => $(id).click());
        button.dataset.control = id;
        bar.append(button);
      }
      doc.body.append(bar);
    }
    syncMini();
  });
