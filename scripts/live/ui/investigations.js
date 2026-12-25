import { $, el, btn, options, check, details, show, run, modal, close, notify } from "./ui.js";
import { rpc } from "./channel.js";

let environments = [],
  tools = [],
  latest,
  privateMode = false,
  autoEnv = true;
const groups = new Set();
const ongoing = new Set(["queued", "investigating", "planned", "experimenting", "verifying"]);
const selected = () => environments.find((it) => it.id === $("environment").value);
const providers = () => [$("provider").value, $("textProvider").value];
const allowed = (env) =>
  providers().every((id) => env.models.includes(id)) &&
  ($("provider").value !== "local" || env.offline);
const control = (action, opts = {}) => rpc("investigation", { action, ...opts });

function prepareResearch(preview, saved = null, target = "") {
  environments = preview.environments || [];
  autoEnv = !saved;
  $("connections").hidden = !environments.length;
  options(
    $("environment"),
    [["", "No live connection"], ...environments.map((e) => [e.id, e.label])],
    saved?.environment ?? environments.find((e) => e.default && allowed(e))?.id ?? "",
  );
  $("memoryChoice").replaceChildren();
  if (preview.history?.length) {
    const row = check(
      $("memoryChoice"),
      "Search previous interviews for this product",
      !!saved?.memory,
      () => policy(),
    );
    row.querySelector("input").id = "memory";
  }
  $("automatic").checked = saved?.automatic ?? true;
  $("notifyDone").checked = saved?.notify ?? false;
  for (const [k, v] of Object.entries({ minutes: 20, requests: 40, experiments: 3 }))
    $(k).value = saved?.[k] ?? v;
  configure(saved?.groups, target || saved?.location || "");
}

function configure(saved, target = "") {
  const box = $("capabilities"),
    env = selected();
  box.replaceChildren();
  groups.clear();
  $("targetRow").hidden = !env;
  $("target").value = env ? target : "";
  $("target").placeholder = env?.target_hint || "";
  $("targetHint").textContent = env
    ? "Pin a record now or change it in Investigations." +
      (env.demo ? " Open a linked browser there to follow navigation." : "")
    : "";
  if (env)
    for (const [key, cap] of Object.entries(env.capabilities)) {
      const use = !cap.disabled && (saved ? saved.includes(key) : cap.default);
      if (use) groups.add(key);
      const item = el("div", "", "capability");
      const row = check(item, cap.label, use, (on) => {
        if (on) groups.add(key);
        else groups.delete(key);
        policy();
      });
      row.querySelector("input").disabled = !!cap.disabled;
      row.querySelector("input").dataset.group = key;
      if (cap.active) row.append(el("span", "Changes test data", "tag changed"));
      item.append(el("p", cap.disabled || cap.description, "small muted"));
      box.append(item);
    }
  policy();
}

function policy() {
  const env = selected(),
    memory = $("memory")?.checked;
  const active =
    env &&
    Array.from(groups).some((k) => env.capabilities[k].active) &&
    Number($("experiments").value) > 0;
  let text = memory ? "Earlier session excerpts may be used. " : "";
  if (env && groups.size) {
    text += env.label + " · " + (active ? "Isolated experiments allowed. " : "Read-only. ");
    text +=
      $("textProvider").value === "local"
        ? "No cloud research."
        : "Selected evidence may go to the notes model. Findings can return to the interviewer.";
  }
  show("access", text);
}

function routeResearch() {
  const dd = $("environment");
  environments.forEach((env, n) => (dd.options[n + 1].disabled = !allowed(env)));
  if (selected() && !allowed(selected())) {
    dd.value = "";
    configure();
  } else if (autoEnv && !selected() && environments.some((e) => e.default && allowed(e))) {
    dd.value = environments.find((e) => e.default && allowed(e)).id;
    configure();
  }
  for (const box of $("capabilities").querySelectorAll("input")) {
    const cap = selected()?.capabilities[box.dataset.group];
    if (!cap?.image) continue;
    box.disabled = !!cap.disabled || $("textProvider").value === "local";
    if (box.disabled) {
      box.checked = false;
      groups.delete(box.dataset.group);
    }
  }
  policy();
}
$("environment").onchange = () => {
  autoEnv = false;
  configure();
};
$("experiments").oninput = policy;

function settings() {
  return {
    environment: $("environment").value,
    location: $("target").value.trim(),
    groups: [...groups],
    automatic: $("automatic").checked,
    memory: !!$("memory")?.checked,
    notify: $("notifyDone").checked,
    minutes: Number($("minutes").value),
    requests: Number($("requests").value),
    experiments: Number($("experiments").value),
  };
}
function validateResearch() {
  for (const key of ["minutes", "requests", "experiments"]) {
    if (!$(key).value || !$(key).validity.valid) {
      $("limits").open = true;
      $(key).focus();
      throw new Error("Check the investigation limits.");
    }
  }
}

function question(note = "", job = "") {
  const input = el("textarea");
  input.placeholder = "Which part should the researcher check?";
  input.rows = 3;
  input.maxLength = 900;
  modal(
    job ? "Redirect investigation" : "Investigate feedback",
    input,
    el(
      "p",
      job
        ? "This stops the old question and keeps its evidence."
        : "The result will stay with this observation.",
      "small muted",
    ),
  );
  $("actions").append(
    btn("Cancel", close),
    btn(
      "Investigate",
      async () => {
        if (!input.value.trim()) throw new Error("Enter a question.");
        await control(job ? "redirect" : "new", { note, job, question: input.value.trim() });
        close();
        $("showInvestigations").click();
      },
      "primary",
    ),
  );
  input.focus();
}

function changeTarget() {
  const input = el("input");
  input.value = latest.settings.location;
  input.placeholder = selected()?.target_hint || "Record ID or URL";
  modal(
    "Follow a record",
    input,
    el(
      "p",
      "New observations use this record. Existing investigations stay bound to the earlier record.",
      "small muted",
    ),
  );
  $("actions").append(
    btn("Cancel", close),
    btn(
      "Apply",
      async () => {
        await rpc("bind", { location: input.value.trim() });
        close();
      },
      "primary",
    ),
  );
  input.focus();
}

function invokeTool() {
  const select = el("select"),
    form = el("div", "", "toolForm");
  options(
    select,
    tools.map((t) => [t.name, t.name.replaceAll("_", " ")]),
    tools[0].name,
  );
  modal("Run a product tool", select, form);
  const render = () => {
    const tool = tools.find((t) => t.name === select.value),
      fields = {};
    form.replaceChildren(el("p", tool.description));
    for (const [name, field] of Object.entries(tool.input_schema.properties)) {
      const label = el("label", name.replaceAll("_", " "));
      const input = el(field.enum ? "select" : field.maxLength > 200 ? "textarea" : "input");
      if (field.enum)
        options(
          input,
          field.enum.map((v) => [v, v]),
          field.enum[0],
        );
      if (field.type === "integer") input.type = "number";
      if (field.type === "boolean") input.type = "checkbox";
      input.required = tool.input_schema.required.includes(name);
      if (field.maxLength) input.maxLength = field.maxLength;
      if (field.description) input.placeholder = field.description;
      label.append(input);
      form.append(label);
      fields[name] = input;
    }
    const blocked = tool.needs_target && !latest.settings.target.id;
    if (blocked) form.append(el("p", "Follow a record before using this tool.", "callout"));
    if (tool.kind === "experiment")
      form.append(el("p", tool.cost || "A temporary test resource will be created.", "callout"));
    const start = btn(
      tool.kind === "experiment" ? "Plan experiment" : "Inspect",
      async () => {
        const args = {};
        for (const [key, control] of Object.entries(fields)) {
          if (!control.reportValidity()) return;
          if (control.type === "checkbox") args[key] = control.checked;
          else if (control.value)
            args[key] = control.type === "number" ? Number(control.value) : control.value;
        }
        await rpc("live_tool", { name: tool.name, args });
        close();
      },
      "primary",
    );
    start.disabled = blocked;
    $("actions").replaceChildren(btn("Cancel", close), start);
  };
  select.onchange = render;
  render();
}

function timeline(rows) {
  const list = el("ol", "", "timeline");
  for (const row of [...rows].reverse()) {
    const entry = el("li", "", "event-" + row.kind);
    const label = [new Date(row.time).toLocaleTimeString(), row.kind, row.job, row.note]
      .filter(Boolean)
      .join(" · ");
    entry.append(el("span", label, "small muted"), el("p", row.message));
    const extra = [row.target, row.effect, row.cost, row.operation].filter(Boolean).join(" · ");
    if (extra) entry.append(el("p", extra, "small muted"));
    if (row.parameters && Object.keys(row.parameters).length)
      entry.append(details("Request details", JSON.stringify(row.parameters, null, 2)));
    list.append(entry);
  }
  return list;
}

async function openEvidence(job, id) {
  const record = await rpc("evidence", { job: job.id, id });
  const panel = el("div", "", "evidenceViewer");
  panel.append(el("p", job.question));
  if (record.job.target?.label) panel.append(el("p", record.job.target.label, "small muted"));
  for (const action of record.operations) {
    panel.append(
      el("p", action.plan, "hint"),
      el("p", action.status + " · cleanup " + action.cleanup, "small"),
    );
    if (action.result?.summary) panel.append(el("p", action.result.summary));
  }
  if (record.evidence.length) {
    panel.append(
      el("h3", "Private evidence"),
      el("p", "Excerpts may contain case information. Review before sharing.", "small muted"),
    );
    for (const entry of record.evidence) {
      const location = entry.source
        ? entry.source + (entry.lines ? " · " + entry.lines : "")
        : "Recovered operation";
      panel.append(
        details(
          location,
          entry.at + "\n" + (entry.excerpt ?? JSON.stringify(entry.result, null, 2)),
        ),
      );
    }
  }
  panel.append(el("h3", "Action history"), timeline(record.activity));
  modal("Investigation " + job.id, panel);
}

function jobCard(job, action, id) {
  const card = el("article", "", "job job-" + job.status);
  const head = el("div", "", "row");
  head.append(
    el("span", [job.id, job.note_id].filter(Boolean).join(" · "), "eyebrow"),
    el("span", "", "spacer"),
    el("span", job.status, "tag"),
  );
  card.append(head, el("h3", job.question));
  if (job.target?.label) card.append(el("p", job.target.label, "small muted"));
  if (job.superseded) card.append(el("p", "An updated observation replaces this one.", "hint"));
  if (job.action && job.answer) {
    let result = job.answer;
    try {
      result = JSON.stringify(JSON.parse(result), null, 2);
    } catch {
      /* truncated excerpt */
    }
    card.append(el("pre", result));
  } else if (job.answer || job.reason) card.append(el("p", job.answer || job.reason));
  for (const key of ["verified", "hypothesis", "unresolved"])
    if (job[key])
      card.append(el("p", key[0].toUpperCase() + key.slice(1) + " · " + job[key], "small"));
  if (job.references.length)
    card.append(details("Evidence · " + job.references.length, job.references.join("\n")));
  if (job.impact || job.proposal || job.verification) {
    card.append(
      details(
        "Impact and verification",
        [job.impact, job.rationale, job.proposal, job.verification].filter(Boolean).join("\n\n"),
      ),
    );
  }
  card.append(btn("Activity and evidence", () => openEvidence(job, id), "link", "history"));
  if (action) {
    const buttons = el("div", "", "actions");
    if (ongoing.has(job.status)) buttons.append(btn("Pause", () => action("pause", job.id)));
    if (job.status === "paused") buttons.append(btn("Resume", () => action("resume", job.id)));
    if (ongoing.has(job.status) || job.status === "paused")
      buttons.append(btn("Cancel", () => action("cancel", job.id)));
    if (!job.action && !job.superseded) {
      buttons.append(btn("Redirect", () => question(job.note_id, job.id), "link"));
      if (!ongoing.has(job.status) && job.status !== "paused")
        buttons.append(btn("Recheck", () => action("retry", job.id), "link"));
    }
    card.append(buttons);
  }
  return card;
}

function setTools(items) {
  tools = items;
}
function progress(next) {
  latest = next;
  if (privateMode) return;
  const { jobs, activity, settings: cfg, suspended, usage } = next;
  const active = jobs.filter((j) => ongoing.has(j.status));
  const pending = active.find((j) => j.status === "planned");
  const plan =
    pending && [...activity].reverse().find((a) => a.job === pending.id && a.kind === "plan");
  $("researchStrip").hidden = next.status !== "interview";
  $("researchStrip").classList.toggle("planned", !!plan);
  const recordButton = $("linkedRecord");
  recordButton.hidden = !!plan || suspended || !cfg.environment || !cfg.groups.length;
  recordButton.textContent = cfg.target.label || "Follow a record";
  recordButton.onclick = changeTarget;
  $("cancelPlan").hidden = !plan;
  if (plan) $("cancelPlan").onclick = () => run(() => control("cancel", { job: pending.id }));
  const recent = activity.at(-1);
  $("currentAction").textContent = suspended
    ? "Research paused"
    : plan
      ? "Planned · " +
        [plan.message, plan.effect, plan.cost, "Starts after " + plan.wait_seconds + " seconds."]
          .filter(Boolean)
          .join(" ")
      : [active.length ? active.length + " active" : "Research", recent?.job, recent?.message]
          .filter(Boolean)
          .join(" · ");
  $("holdResearch").textContent = suspended ? "Resume research" : "Pause research";
  $("investigationCount").textContent = active.length || jobs.length;
  const panel = $("investigationPanel");
  const body = document.createDocumentFragment(),
    buttons = el("div", "", "actions");
  buttons.append(btn("New question", () => question(), "secondary", "plus"));
  if (cfg.environment) {
    buttons.append(btn("Follow record", changeTarget));
    if (selected()?.demo && cfg.groups.includes(selected().demo_group))
      buttons.append(
        btn("Open linked demo", async () => {
          await rpc("open_demo");
          notify("Opening a separate browser. Share that window to show the interviewer.");
        }),
      );
    if (tools.length) buttons.append(btn("Product tools", invokeTool));
  }
  if (next.outstanding.length)
    buttons.append(btn("Check pending actions", () => control("reconcile")));
  if (!suspended) body.append(buttons);
  body.append(
    btn(
      "Preliminary report",
      async () => {
        const report = await control("report");
        modal(report.name, el("pre", report.text, "reportText"));
      },
      "link",
      "book",
    ),
  );
  const counters =
    usage.requests +
    "/" +
    cfg.requests +
    " model requests · " +
    usage.experiments +
    "/" +
    cfg.experiments +
    " experiments";
  body.append(el("p", counters, "small muted"));
  if (cfg.environment)
    body.append(
      el("p", selected()?.label + " · " + (cfg.target.label || "No record selected"), "hint"),
    );
  if (Object.keys(next.snapshot).length)
    body.append(
      details(
        "Saved state · " + new Date(next.snapshot_at).toLocaleTimeString(),
        JSON.stringify(next.snapshot, null, 2),
      ),
    );
  if (next.snapshot.same_revision === false)
    body.append(
      el(
        "p",
        "The deployed revision differs from the local checkout. Check implementation claims against the deployed version.",
        "small callout",
      ),
    );
  if (Object.keys(next.screen).length)
    body.append(details("Current screen", JSON.stringify(next.screen, null, 2)));
  if (next.changes.length) body.append(details("Changes to review", next.changes.join("\n")));
  for (const msg of next.outstanding) body.append(el("p", msg, "small callout"));
  const events = el("details");
  events.append(el("summary", "Action history"), timeline(activity));
  events.id = "actionLog";
  events.open = $("actionLog")?.open || false;
  body.append(events);
  if (!jobs.length)
    body.append(el("p", "No investigations yet. Ask a question or add a note.", "small muted"));
  for (const job of [...jobs].reverse()) {
    const card = jobCard(job, suspended ? null : (action, id) => control(action, { job: id }));
    if (job.id === pending?.id && plan)
      card.prepend(el("p", [plan.message, plan.effect, plan.cost].join(" "), "callout"));
    body.append(card);
  }
  const expanded = [...panel.querySelectorAll("details[open]")].map(
    (d) => d.querySelector("summary").textContent,
  );
  panel.replaceChildren(body);
  for (const d of panel.querySelectorAll("details"))
    if (expanded.includes(d.querySelector("summary").textContent)) d.open = true;
}
function privacy(paused) {
  privateMode = paused;
  if (paused) {
    $("researchStrip").hidden = true;
    $("investigationPanel").replaceChildren();
  } else if (latest) progress(latest);
}
$("holdResearch").onclick = () => run(() => control(latest.suspended ? "resume" : "pause"));
$("showInvestigations").onclick = () => document.querySelector('[data-view="research"]').click();

function endMenu(end) {
  const items = el("div", "", "endChoices");
  const choices = [
    [
      "graceful",
      "Stop gracefully",
      "Cancel research, preserve partial findings and write a local report.",
    ],
    [
      "background",
      "Continue in background",
      "Finish only the current queue, clean up, write the report and stop. Limit " +
        (latest?.settings.minutes || 20) +
        " minutes after capture.",
    ],
    [
      "now",
      "Stop now",
      "Cancel immediately. No report. In-flight external operations may still finish.",
    ],
  ];
  for (const [mode, title, message] of choices) {
    const item = btn(
      "",
      () => {
        close();
        return end(mode);
      },
      "endOption " + mode,
    );
    item.id = "end-" + mode;
    item.append(el("strong", title), el("span", message, "small"));
    if (mode === "background" && (privateMode || latest?.suspended)) {
      item.disabled = true;
      item.append(el("span", "Resume research before choosing background work.", "small"));
    }
    items.append(item);
  }
  const count = latest?.jobs.filter((j) => ongoing.has(j.status)).length || 0;
  modal(
    "End interview",
    el("p", "Each option turns off the microphone, screen and live conversation immediately."),
    el(
      "p",
      count + " active or queued · " + (latest?.outstanding.length || 0) + " outstanding actions",
      "small muted",
    ),
    items,
  );
  $("actions").append(btn("Return to interview", close, "link"));
}
export {
  prepareResearch,
  routeResearch,
  settings,
  validateResearch,
  jobCard,
  timeline,
  progress,
  privacy,
  endMenu,
  question,
  setTools,
};
