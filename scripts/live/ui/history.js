import { $, el, btn, show, run, page, modal, close, notify, details } from "./ui.js";
import { rpc } from "./channel.js";
import { jobCard, timeline } from "./investigations.js";

let timer,
  selection,
  prepare,
  generation = 0,
  product,
  onComplete = false;
const stamp = (item) => (item.started ? new Date(item.started).toLocaleString() : item.id);
const headline = (item) => item.objective || item.profile || "Walkthrough";
const count = (n, label) => n + " " + label + (n === 1 ? "" : "s");
const jobsLabel = (item) =>
  Object.entries(item.jobs)
    .map(([k, n]) => n + " " + k)
    .join(" · ") || "No investigations";

function historySetup(prep, label, history) {
  prepare = prep;
  product = label;
  $("history").textContent = history.length ? "Sessions (" + history.length + ")" : "Sessions";
}

async function viewReport(id, name) {
  const text = await rpc("report_view", { id, name });
  const pre = el("pre", text, "reportText");
  modal("Feedback report · " + name, pre);
  $("actions").append(
    btn(
      "Copy Markdown",
      async () => {
        await navigator.clipboard.writeText(text);
        notify("Report copied.");
      },
      "secondary",
      "copy",
    ),
    btn("Close", close, "primary"),
  );
}

function stopTimer() {
  clearTimeout(timer);
  generation++;
}
function endControls(item, refresh, withJobs = false) {
  const box = el("div", "", "actions");
  function control(label, action, style = "secondary", job = "") {
    const button = btn(
      label,
      async () => {
        await rpc("control", { id: item.id, action, job });
        button.disabled = true;
        notify("Request sent. Waiting for the session to confirm.");
        setTimeout(refresh, 500);
      },
      style,
    );
    box.append(button);
  }
  if (item.stop === "background" || item.status === "research") {
    control("Stop gracefully", "graceful");
    control("Stop now", "now", "danger");
  }
  if (withJobs)
    for (const j of item.investigations) {
      if (["queued", "investigating", "planned", "experimenting", "verifying"].includes(j.status))
        control("Cancel " + j.id, "cancel", "link", j.id);
    }
  return box;
}

async function showSession(id, watch = false) {
  stopTimer();
  const g = generation;
  const item = await rpc("history_detail", { id });
  if (g !== generation || $("library").hidden) return;
  selection = item.id;
  for (const b of $("sessionList").children)
    b.setAttribute("aria-current", String(b.dataset.session === selection));
  const box = $("sessionDetail"),
    actions = el("div", "", "actions");
  const content = document.createDocumentFragment();
  content.append(
    el("p", stamp(item) + " · " + item.status, "eyebrow"),
    el("h2", headline(item)),
    el(
      "p",
      [
        count(item.notes, "note"),
        count(item.decisions, "decision"),
        count(item.open, "open question"),
      ].join(" · "),
      "small muted",
    ),
    el("p", jobsLabel(item), "small muted"),
  );
  if (item.parent) content.append(el("p", "Follow-up to " + item.parent, "small muted"));
  for (const outstanding of item.outstanding) content.append(el("p", outstanding, "small callout"));
  if (item.running) {
    content.append(endControls(item, () => run(() => showSession(id, true)), true));
    timer = setTimeout(() => run(() => showSession(id, true)), 1800);
  } else {
    actions.append(
      btn("Resume session", () => prepare(item, "resume"), "primary", "arrow"),
      btn("Follow-up interview", () => prepare(item, "follow_up")),
      btn("Research only", () => {
        const input = el("textarea");
        input.placeholder = "Optional question about the saved findings";
        modal(
          "Continue research without media",
          el(
            "p",
            "Use the saved research model, selected sources and experiment permissions. Charges may apply. Leave the question empty to investigate unfinished notes.",
          ),
          input,
        );
        $("actions").append(
          btn("Cancel", close),
          btn(
            "Start research",
            async () => {
              await rpc("recheck", { id, question: input.value });
              close();
              await showSession(id);
            },
            "primary",
          ),
        );
      }),
      btn(
        "Compare sources",
        async () => {
          const changes = await rpc("compare_sources", { id });
          modal(
            "Changes since this interview",
            el("p", changes.join(" · ") || "No changes in the selected local sources."),
            el("p", "Live data is checked after connecting to an environment.", "small muted"),
          );
        },
        "link",
      ),
      btn(
        "Write new report",
        async () => {
          const name = await rpc("report_create", { id });
          await showSession(id);
          await viewReport(id, name);
        },
        "link",
      ),
    );
    content.append(actions);
    if (watch) notify("Background work ended. Check results and cleanup.");
  }
  if (item.reports.length) {
    const reports = el("div", "", "actions");
    reports.append(el("strong", "Reports"));
    for (const name of [...item.reports].reverse())
      reports.append(btn(name, () => viewReport(item.id, name), "link", "book"));
    content.append(reports);
  }
  if (item.state_changes.length)
    content.append(details("Changes at last review", item.state_changes.join("\n")));
  const settings = {
    provider: item.provider,
    model: item.model,
    research: item.text_model,
    sources: item.scopes,
    environment: item.settings?.environment || "None",
    record: item.settings?.target?.label,
    capabilities: item.settings?.groups,
  };
  content.append(details("Session settings", JSON.stringify(settings, null, 2)));
  if (item.choices.length)
    content.append(
      details("Decisions", item.choices.map((d) => d.decision_id + " · " + d.decision).join("\n")),
    );
  if (item.questions.length) content.append(details("Open questions", item.questions.join("\n")));
  if (item.limitations.length)
    content.append(details("Coverage gaps", item.limitations.join("\n")));
  if (item.observations.length) {
    const observations = el("details");
    observations.append(el("summary", "Observations · " + item.notes));
    for (const n of item.observations) {
      observations.append(
        el("h3", n.note_id + " · " + n.title),
        el("p", [n.ui_location, n.spoken_feedback, n.requested_change].filter(Boolean).join(" · ")),
      );
    }
    content.append(observations);
  }
  if (item.activity.length) {
    const log = el("details");
    log.append(el("summary", "Recent actions"), timeline(item.activity));
    content.append(log);
  }
  if (item.investigations.length) content.append(el("h3", "Investigations"));
  for (const job of [...item.investigations].reverse()) content.append(jobCard(job, null, item.id));
  const opened = watch
    ? [...box.querySelectorAll("details[open]")].map((d) => d.querySelector("summary").textContent)
    : [];
  box.replaceChildren(content);
  for (const d of box.querySelectorAll("details"))
    if (opened.includes(d.querySelector("summary").textContent)) d.open = true;
}

async function library(id) {
  stopTimer();
  const list = await rpc("history");
  page("library");
  $("libraryTitle").textContent = product + " · " + list.length + " saved";
  $("sessionList").replaceChildren();
  $("sessionDetail").replaceChildren(el("p", "No earlier interviews for this workspace.", "muted"));
  for (const s of list) {
    const button = btn("", () => showSession(s.id), "sessionRow");
    button.dataset.session = s.id;
    button.append(
      el("strong", headline(s)),
      el("span", stamp(s), "small muted"),
      el("span", s.status + " · " + count(s.notes, "note"), "small"),
    );
    $("sessionList").append(button);
  }
  if (list.length) await showSession(list.some((s) => s.id === id) ? id : list[0].id);
}
$("history").onclick = () => run(() => library());
$("reloadHistory").onclick = () => run(() => library(selection));
$("memorySearch").onsubmit = (event) => {
  event.preventDefault();
  run(async () => {
    const matches = await rpc("memory_search", { query: $("memoryTerm").value });
    const results = el("div", "", "evidenceViewer");
    if (!matches.length) results.append(el("p", "No matches in previous interviews."));
    for (const match of matches) {
      results.append(
        el("p", match.excerpt),
        btn(
          match.source,
          async () => {
            close();
            await showSession(match.source.split("/")[0]);
          },
          "link",
          "history",
        ),
      );
    }
    modal("Previous interviews", results);
  });
};
$("backSetup").onclick = () => {
  stopTimer();
  if (onComplete) location.reload();
  else page("prep");
};

async function wrapup(id, wasRunning = false) {
  stopTimer();
  const g = generation;
  const item = await rpc("history_detail", { id });
  if (g !== generation || $("complete").hidden) return;
  onComplete = true;
  const panel = $("wrapup");
  const lines = el("div", "", "resultSummary");
  const interrupted = item.status === "stopped";
  $("completeTitle").textContent = item.running
    ? "Research continues"
    : interrupted
      ? "Interview stopped"
      : "Interview saved";
  lines.append(
    el("p", "Microphone, sharing and conversation ended."),
    el("p", jobsLabel(item), "small"),
  );
  if (item.submissions)
    lines.append(
      el(
        "p",
        count(item.submissions, "isolated experiment submission") +
          " · " +
          item.outstanding.length +
          " pending checks",
        "small",
      ),
    );
  for (const o of item.outstanding) lines.append(el("p", o, "small callout"));
  if (item.running) {
    lines.append(
      el(
        "p",
        "You can close this tab. The remaining queue will finish within its limits.",
        "small muted",
      ),
      endControls(item, () => run(() => wrapup(id, true)), true),
    );
    timer = setTimeout(() => run(() => wrapup(id, true)), 1300);
  } else {
    if (item.report)
      lines.append(
        btn("View " + item.report, () => viewReport(id, item.report), "primary", "book"),
      );
    else
      lines.append(
        el(
          "p",
          interrupted
            ? "No new report. Unfinished evidence may be missing."
            : "No report is available. Check session history.",
          "small muted",
        ),
      );
    if (wasRunning) {
      document.title = "Research finished · Live interviewer";
      notify("Research finished. Review results and cleanup.");
    }
  }
  lines.append(btn("View session and activity", () => library(id), "link", "history"));
  panel.replaceChildren(lines);
}
export { historySetup, library, wrapup };
