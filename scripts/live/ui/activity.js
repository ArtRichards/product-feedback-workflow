import { $, el, btn, notify, details, modal, close, labels, sourceNames } from "./ui.js";
import { rpc, send } from "./channel.js";
import { question } from "./investigations.js";
let view = "notes",
  call;
const transcript = [],
  stills = [];
function addTranscript(msg) {
  transcript.push(msg);
  if (view === "transcript") renderActivity();
}
function addStill(file) {
  stills.unshift(file);
  renderActivity();
}
function setActivity(state) {
  call = state;
  renderActivity();
}
function frame(file) {
  const link = el("a");
  link.href = "/frames/" + encodeURIComponent(file);
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  const img = el("img");
  img.alt = "Open captured still " + file;
  img.loading = "lazy";
  img.src = link.href;
  link.append(img);
  return link;
}
function editNote(note) {
  const fields = {
    title: "Title",
    spoken_feedback: "Reported feedback",
    ui_location: "Location",
    requested_change: "Expected outcome",
    open_questions: "Open question",
  };
  const inputs = {};
  modal("Edit " + note.note_id);
  for (const [key, name] of Object.entries(fields)) {
    const label = el("label", name),
      input = el("textarea");
    input.rows = 2;
    input.maxLength = 1200;
    input.value = note[key];
    inputs[key] = input;
    label.append(input);
    $("body").append(label);
  }
  $("actions").append(
    el("span", "", "spacer"),
    btn("Cancel", close),
    btn(
      "Update note",
      async () => {
        if (!inputs.title.value.trim()) throw new Error("Give this note a title.");
        const changes = Object.fromEntries(
          Object.entries(inputs)
            .filter(([k, node]) => note[k] !== node.value)
            .map(([k, node]) => [k, node.value]),
        );
        await rpc("edit", { id: note.note_id, fields: changes });
        close();
      },
      "primary",
    ),
  );
}
function renderActivity() {
  if (!call) return;
  const box = $("activity");
  const questions = call.notes.filter((n) => n.open_questions);
  $("noteCount").textContent = call.notes.length;
  $("qCount").textContent = questions.length;
  for (const tab of $("tabs").children)
    tab.setAttribute("aria-pressed", String(view === tab.dataset.view));
  const content = document.createDocumentFragment();
  if (call.status === "paused") {
    content.append(el("p", "Activity is hidden during privacy pause.", "empty"));
  } else if (view === "transcript") {
    for (const entry of transcript) {
      const row = el("article");
      row.append(
        el("strong", entry.speaker + " · " + entry.time, "small muted"),
        el("p", entry.text),
      );
      content.append(row);
    }
  } else if (view === "context") {
    for (const level of Object.keys(labels))
      if (call.selected[level]) content.append(details(labels[level], call.selected[level].text));
    content.append(details("Working memory", JSON.stringify(call.memory, null, 2)));
    content.append(
      el("h3", "Research"),
      el(
        "p",
        call.context_stats.selected_scopes.map((k) => sourceNames[k]).join(" · ") ||
          "No sources enabled.",
        "small muted",
      ),
    );
    for (const item of [...call.research].reverse()) {
      const row = el("article");
      row.append(
        el("strong", item.question),
        el("p", item.result.answer),
        el("p", item.result.references.join(" · "), "small muted"),
      );
      if (item.result.searches?.length) {
        const searches = item.result.searches.map((s) => {
          const label =
            s.tool === "read_match" ? "Read surrounding lines" : sourceNames[s.scope] || "Search";
          const count = s.matches === 1 ? "1 match" : s.matches + " matches";
          return label + " · " + count + (s.archived ? " (" + s.archived + " archived)" : "");
        });
        row.append(details("Sources checked", searches.join("\n")));
      }
      content.append(row);
    }
  } else {
    if (view === "notes") {
      if (stills.length) {
        const group = el("article");
        group.append(...stills.map(frame));
        content.append(group);
      }
      for (const d of call.decisions)
        content.append(el("p", d.decision_id + " · " + d.decision, "hint"));
    }
    for (const n of [...(view === "notes" ? call.notes : questions)].reverse()) {
      const row = el("article"),
        head = el("div", "", "row");
      head.append(
        el("span", n.note_id, "tag"),
        el("span", n.session_time, "small muted"),
        el("span", "", "spacer"),
        btn("Edit", () => editNote(n), "link", "edit"),
      );
      head.append(btn("Investigate", () => question(n.note_id), "link", "search"));
      row.append(head, el("h3", n.title));
      if (view === "notes") {
        for (const [label, k] of [
          ["Reported", "spoken_feedback"],
          ["Location", "ui_location"],
          ["Observed", "observed_evidence"],
          ["Requested", "requested_change"],
        ]) {
          if (n[k] && n[k] !== n.title) row.append(el("p", label + " · " + n[k]));
        }
        row.append(...n.stills.map(frame));
      }
      if (n.open_questions) row.append(el("p", n.open_questions, "hint"));
      content.append(row);
    }
  }
  if (!content.childNodes.length) {
    content.append(
      el(
        "p",
        {
          notes: "Your observations and captured stills will appear here.",
          transcript: "Speech appears here as the interview progresses.",
          questions: "No outstanding questions.",
        }[view],
        "empty",
      ),
    );
  }
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  const research = view === "research" && call.status !== "paused";
  box.hidden = research;
  $("investigationPanel").hidden = !research;
  box.replaceChildren(content);
  if (view === "transcript" && atBottom) box.scrollTop = box.scrollHeight;
  const lookup = view === "context",
    local = call.protocol === "local";
  $("entryLabel").textContent = lookup
    ? "Search selected sources"
    : local
      ? "Typed feedback"
      : "Quick note";
  $("text").placeholder = lookup
    ? "Look up a product detail…"
    : local
      ? "Describe a problem or idea…"
      : "Add a note…";
  $("entry")
    .querySelector("button")
    .setAttribute("aria-label", lookup ? "Search" : "Add note");
  $("scopeLabel").hidden = view !== "context";
  $("entry").hidden = call.status !== "connected" || !["notes", "context"].includes(view);
  if (call.status === "paused") $("text").value = "";
}
const entries = {};
for (const tab of $("tabs").children)
  tab.onclick = () => {
    entries[view] = $("text").value;
    view = tab.dataset.view;
    $("text").value = entries[view] || "";
    renderActivity();
  };
$("text").onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("entry").requestSubmit();
  }
};
$("entry").onsubmit = (e) => {
  e.preventDefault();
  const text = $("text").value.trim();
  if (!text) return;
  if (view === "context") {
    send({ type: "lookup", query: text, scope: $("queryScope").value });
    notify("Searching selected sources…");
  } else send({ type: call.protocol === "local" ? "rehearse" : "note", text });
  $("text").value = "";
};

export { setActivity, addStill, addTranscript };
