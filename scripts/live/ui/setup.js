import {
  $,
  el,
  btn,
  options,
  check,
  details,
  icon,
  show,
  page,
  notify,
  run,
  modal,
  close,
  labels,
  sourceNames,
} from "./ui.js";
import { rpc } from "./channel.js";
import { prepareResearch, settings, routeResearch, validateResearch } from "./investigations.js";
import { historySetup, library } from "./history.js";

let config,
  preview,
  busy = false;
let drafts = {},
  scopes = new Set(),
  continuation = null;
const levels = ["product", "session"];
const behaviours = {
  quiet: "Answers questions and clarifies important details. Pauses can stay silent.",
  listen: "Only responds when you explicitly invite an answer. Notes continue silently.",
  conversational: "Follows up on your feedback and waits for your response.",
  proactive: "Offers questions and suggestions at natural breaks.",
};
const estimateTokens = (text) => Math.ceil(new TextEncoder().encode(text).length / 4);
async function initialise(settings) {
  config = settings;
  $("host").className = "status ready";
  $("host").textContent = "Local workspace";
  options(
    $("product"),
    config.products.map((name, i) => [i, name]),
    0,
  );
  const names = { openai: "OpenAI", gemini: "Gemini", anthropic: "Anthropic" };
  const modelOptions = (key) =>
    Object.entries(config[key]).map(([id, model]) => [
      id,
      id === "local"
        ? key === "live"
          ? "Local walkthrough"
          : "Local · verbatim notes"
        : names[id] + " · " + model.replace(/^claude-sonnet-(\d+)-(\d+)$/, "Claude Sonnet $1.$2"),
    ]);
  options($("provider"), modelOptions("live"), config.provider);
  options($("textProvider"), modelOptions("text"), config.text_provider);
  $("mode").value = config.mode;
  $("frequency").value = config.frequency;
  page("prep");
  await loadProfile(config.profile, config.objective, config.build);
  const requested = sessionStorage.getItem("continueInterview");
  sessionStorage.removeItem("continueInterview");
  if (requested) {
    const request = JSON.parse(requested);
    $("product").value = request.product;
    await loadProfile("general");
    await restore(await rpc("history_detail", { id: request.id }), request.kind);
  } else if (config.resume || config.follow_up) {
    const item = await rpc("history_detail", { id: config.resume || config.follow_up });
    if (item.running) await library(item.id);
    else await restore(item, config.resume ? "resume" : "follow_up");
  }
}
function texts() {
  return Object.fromEntries(levels.map((k) => [k, drafts[k].text]));
}
function choices() {
  return {
    texts: texts(),
    include: levels.filter((k) => drafts[k].use),
    scopes: [...scopes],
    investigations: settings(),
    ...continuation,
    mode: $("mode").value,
    frequency: $("frequency").value,
    provider: $("provider").value,
    text_provider: $("textProvider").value,
    send_stills: $("visual").checked && !$("visualRow").hidden,
  };
}
function loading(value) {
  busy = value;
  for (const id of [
    "product",
    "profile",
    "new",
    "save",
    "refresh",
    "objective",
    "build",
    "provider",
    "textProvider",
  ])
    $(id).disabled = value;
  $("briefs").inert = value;
  $("scopes").inert = value;
  $("connections").inert = $("limits").inert = value;
  $("history").disabled = value;
  if (config) routing();
}

async function loadProfile(profile, objective = null, build = null, keep = false) {
  loading(true);
  try {
    const next = await rpc("preview", {
      profile,
      objective,
      build,
      product: Number($("product").value),
    });
    useProfile(next, keep);
  } finally {
    loading(false);
  }
}
function useProfile(next, keep) {
  preview = next;
  options(
    $("profile"),
    preview.profiles.map((name) => [name, name.replaceAll("-", " ")]),
    preview.profile,
  );
  $("objective").value = preview.objective;
  $("build").value = preview.build;
  for (const level of levels) {
    const info = preview.briefs[level],
      prev = drafts[level];
    const edited = keep && prev?.edited;
    drafts[level] = {
      use: keep ? prev.use : true,
      edited: !!edited,
      text: edited
        ? prev.text
        : info.state === "changed" && !info.conflicts.length
          ? info.proposal
          : info.saved || info.proposal,
    };
  }
  const counts = preview.stats.documents_by_scope;
  if (!keep) {
    continuation = null;
    show("continuation", "");
    $("consent").textContent = "Selected briefs are saved at start.";
    prepareResearch(preview, null, config.target);
    scopes = new Set(
      Object.keys(counts).filter((k) => k !== "tickets" && (k !== "code" || preview.include_code)),
    );
  }
  historySetup(restore, $("product").selectedOptions[0].textContent, preview.history || []);
  $("scopes").replaceChildren();
  for (const [k, name] of Object.entries(sourceNames)) {
    if (!counts[k]) continue;
    const row = check($("scopes"), name, scopes.has(k), (on) => {
      on ? scopes.add(k) : scopes.delete(k);
      routing();
    });
    row.querySelector("input").dataset.scope = k;
    row.append(el("span", counts[k], "small muted"));
  }
  if (!preview.stats.documents_total)
    $("scopes").append(el("p", "No sources configured.", "small muted"));
  $("sourceCount").textContent =
    preview.stats.documents_total +
    (preview.stats.documents_total === 1 ? " document" : " documents");
  $("build").placeholder = preview.default_build || "e.g. Staging";
  show("warnings", preview.warnings.join("\n"));
  renderBriefs();
}

async function restore(item, kind) {
  if (
    (inputsChanged() || levels.some((k) => drafts[k]?.edited)) &&
    !window.confirm(
      "Leave your current setup and load the saved interview? Unsaved edits will be lost.",
    )
  )
    return;
  // A completed session's media objects and callbacks belong to the old page.
  if ($("controls").parentNode.id === "controlsLive") {
    sessionStorage.setItem(
      "continueInterview",
      JSON.stringify({ kind, id: item.id, product: $("product").value }),
    );
    location.reload();
    return;
  }
  await loadProfile(item.profile, item.objective, item.build);
  continuation = { [kind]: item.id };
  for (const level of levels) {
    drafts[level].use = !!item.briefs[level];
    if (item.briefs[level]) {
      drafts[level].text = item.briefs[level].text;
      drafts[level].edited = true;
    }
  }
  $("provider").value = config.force_local
    ? "local"
    : item.provider ||
      Object.keys(config.live).find((k) => config.live[k] === item.model) ||
      config.provider;
  $("textProvider").value = item.text_provider || $("provider").value;
  $("visual").checked = item.visual;
  $("mode").value = item.mode;
  $("frequency").value = item.frequency;
  $("scopes")
    .querySelectorAll("input")
    .forEach((box) => {
      box.checked = item.scopes.includes(box.dataset.scope);
      box.dispatchEvent(new Event("change"));
    });
  prepareResearch(preview, item.settings, config.target);
  const label = kind === "resume" ? "Resume" : "Follow-up to";
  show(
    "continuation",
    label +
      " " +
      item.id +
      " · " +
      item.notes +
      " notes · " +
      item.open +
      " open questions. " +
      "Review permissions and earlier briefs. A continuation summary will accompany the selected context. " +
      (item.outstanding.length ? "Earlier operations need reconciliation. " : "") +
      "Media stays off until you start.",
  );
  $("continuation").append(
    btn(
      "New session instead",
      () => {
        $("visual").checked = false;
        $("provider").value = config.provider;
        $("textProvider").value = config.text_provider;
        $("mode").value = config.mode;
        $("frequency").value = config.frequency;
        return loadProfile(config.profile, config.objective, config.build);
      },
      "link",
    ),
  );
  $("consent").textContent =
    "Briefs stay with this interview. Use Save briefs to update the shared profile.";
  page("prep");
  renderBriefs();
}
function renderBriefs() {
  $("briefs").replaceChildren();
  for (const level of levels) {
    const info = preview.briefs[level],
      draft = drafts[level];
    const box = el("article", "", "brief"),
      head = el("div", "", "row");
    check(head, labels[level], draft.use, (on) => {
      draft.use = on;
      routing();
    });
    const review = info.state === "changed" && !draft.edited;
    head.append(
      el("span", "", "spacer"),
      btn(review ? "Review changes" : "Edit", () => editBrief(level), "link", "edit"),
    );
    const excerpt =
      draft.text
        .replace(/^# .*$/m, "")
        .replace(/^##? .+$/gm, "")
        .replace(/^[-*] /gm, "")
        .trim() || "Empty brief";
    const line = el("div", "", "row stats");
    const count = estimateTokens(draft.text);
    line.append(
      el(
        "span",
        draft.edited
          ? "Edited"
          : { current: "Current", new: "Draft", changed: "Changes found" }[info.state],
        "tag " + info.state,
      ),
      el("span", "~" + count + " tokens"),
    );
    if (count > info.target) line.append(el("span", "Over target · " + info.target, "tag changed"));
    if (draft.text.length > info.max_chars)
      line.append(el("span", "Shorten before using", "tag changed"));
    if (info.edited && !draft.edited) line.append(el("span", "Manual edits"));
    box.append(head, el("p", excerpt), line);
    if (level === "product" && info.generator === "local" && !draft.edited && !info.edited) {
      // The offline draft quotes the sources. Say so, and keep a written summary one step away.
      const provider = $("textProvider").value;
      const remote = provider !== "local" && config.available[provider];
      const note = el(
        "p",
        "Quoted from your sources, not summarised. " +
          (remote ? "" : "Edit it to say what matters for this review."),
        "small muted notice",
      );
      if (remote)
        note.append(
          btn(
            "Write a summary with " + config.text[provider],
            () => editBrief(level, false, draft.text, true),
            "link",
          ),
        );
      box.append(note);
    }
    $("briefs").append(box);
  }
  routing();
}
function editBrief(level, comparing = false, initialText = drafts[level].text, write = false) {
  const data = preview.briefs[level],
    draft = drafts[level];
  const editor = el("textarea");
  editor.rows = 10;
  editor.value = initialText;
  editor.setAttribute("aria-label", labels[level]);
  const count = el("p", "", "small muted");
  editor.oninput = () =>
    (count.textContent =
      "~" +
      estimateTokens(editor.value) +
      " tokens · target " +
      data.target +
      " · " +
      editor.value.length +
      " / " +
      data.max_chars +
      " characters");
  editor.oninput();
  modal(labels[level], editor, count);
  if (comparing || data.generated !== draft.text || data.state === "changed" || data.edited) {
    const compare = el("details");
    compare.open = comparing || data.state === "changed";
    compare.append(el("summary", "Compare saved and generated text"));
    const diff = el("div", "", "diff");
    for (const [label, text] of [
      ["Saved", data.saved],
      ["Generated", data.generated],
    ]) {
      const section = el("div");
      section.append(el("h3", label), el("pre", text || "No saved version"));
      diff.append(section);
    }
    compare.append(diff);
    if (data.conflicts.length)
      compare.append(
        el(
          "p",
          "Manual changes preserved in " +
            data.conflicts.join(", ") +
            ". Review before replacing them.",
          "callout",
        ),
      );
    compare.append(
      btn("Apply merged draft", () => {
        editor.value = data.proposal;
        editor.oninput();
      }),
      btn(
        "Use generated text",
        () => {
          editor.value = data.generated;
          editor.oninput();
        },
        "link",
      ),
    );
    $("body").append(compare);
  }
  const refs = Object.entries(data.sources)
    .map(([title, sources]) => title + "\n" + sources.join("\n"))
    .join("\n\n");
  $("body").append(details("Sources · " + data.generator, refs || "No source documents selected."));
  if (data.history.length) {
    const row = el("div", "", "row"),
      revisions = el("select");
    revisions.setAttribute("aria-label", "Saved versions");
    options(
      revisions,
      data.history.map((id) => [id, id.slice(0, 8) + " · " + id.slice(9, 15) + " UTC"]),
      data.history[0],
    );
    row.append(
      revisions,
      btn("Load revision", async () => {
        editor.value = await rpc("prior", { level, revision: revisions.value });
        editor.oninput();
      }),
    );
    $("body").append(row);
  }
  const provider = $("textProvider").value;
  if (provider !== "local" && config.available[provider]) {
    const refine = el("details");
    refine.open = write;
    refine.append(
      el("summary", "Write with " + config.text[provider]),
      el(
        "p",
        level === "product"
          ? "This sends extracts of baseline, foundation and documentation sources to the selected text model. Review the new draft before applying it."
          : "This sends the session draft, objective and included product brief to the selected text model.",
        "small muted",
      ),
    );
    const action = btn("Generate proposal", async () => {
      action.disabled = true;
      action.textContent = "Generating…";
      try {
        const result = await rpc("refine", {
          level,
          text_provider: provider,
          product_text: drafts.product.use ? drafts.product.text : "",
        });
        // The user can close the editor or switch products during a slow request.
        if (!editor.isConnected || !$("dialog").open || preview.briefs[level] !== data) return;
        preview.briefs[level] = result;
        close();
        // Nothing of the operator's to protect in an untouched draft. Show the new text.
        const untouched = !data.edited && !draft.edited && editor.value.trim() === draft.text;
        editBrief(level, true, untouched ? result.generated : editor.value);
      } finally {
        action.disabled = false;
        action.textContent = "Generate proposal";
      }
    });
    refine.append(action);
    $("body").append(refine);
    if (write) action.focus();
  }
  $("actions").append(
    el("span", "", "spacer"),
    btn("Cancel", close),
    btn(
      "Use edits",
      () => {
        if (!editor.value.trim() || editor.value.trim().length > data.max_chars)
          throw new Error("Check the length or omit this brief.");
        draft.text = editor.value.trim();
        draft.edited = true;
        close();
        renderBriefs();
      },
      "primary",
    ),
  );
}
function routing() {
  const provider = $("provider").value;
  const local = provider === "local";
  if (local) $("textProvider").value = "local";
  const text = $("textProvider").value;
  $("textProvider").disabled = busy || local;
  $("visualRow").hidden = text === "local";
  $("behaviour").textContent = local
    ? "Local walkthrough uses typed notes and optional screen capture. Voice controls are off."
    : behaviours[$("frequency").value];
  $("mode").disabled = $("frequency").disabled = local;
  const total = levels.reduce(
    (n, k) => n + (drafts[k]?.use ? estimateTokens(drafts[k].text) : 0),
    0,
  );
  $("budget").textContent = "~" + total + " tokens selected";
  const missing = [...new Set([provider, text])].filter((p) => !config.available[p]);
  const route = local
    ? "Typed notes and frames stay on this device. No model calls."
    : "Mic, shared screen and selected briefs go to " +
      config.live[provider] +
      ". " +
      (text === "local"
        ? "Notes are extracted locally. Requested facts may return to the interviewer."
        : "Briefs, speech text" +
          ($("visual").checked ? ", stills" : "") +
          " and matching excerpts go to " +
          config.text[text] +
          ".") +
      " Provider usage may incur charges.";
  $("routing").textContent = route;
  routeResearch();
  const warning = $("missing");
  warning.replaceChildren();
  warning.hidden = !missing.length;
  if (missing.length) {
    const message =
      config.key_mismatch && missing.includes("openai")
        ? "OpenAI key mismatch. Set OPENAI_INTERVIEW_API_KEY in .env.local and restart. "
        : "Set " +
          missing
            .map((p) =>
              p === "anthropic"
                ? "ANTHROPIC_API_KEY or ANTHROPIC_KEY_FILE"
                : p.toUpperCase() + "_API_KEY",
            )
            .join(" and ") +
          " and restart the launcher. ";
    warning.append(
      message,
      btn(
        "Try a local walkthrough",
        () => {
          $("provider").value = "local";
          routing();
        },
        "link",
      ),
    );
  }
  $("start").disabled =
    busy ||
    !preview ||
    !!missing.length ||
    levels.some((k) => drafts[k]?.use && drafts[k].text.length > preview.briefs[k].max_chars);
  $("start").replaceChildren(
    continuation?.resume
      ? "Resume session"
      : continuation?.follow_up
        ? "Start follow-up"
        : local
          ? "Start walkthrough"
          : "Start interview",
    icon("arrow"),
  );
  $("save").disabled = busy || !levels.some((k) => drafts[k]?.use);
}

let previousProduct = 0;
function switchProfile(product, name) {
  function load() {
    close();
    return loadProfile(name)
      .then(() => {
        previousProduct = product;
      })
      .catch((error) => {
        $("product").value = previousProduct;
        $("profile").value = preview.profile;
        throw error;
      });
  }
  if (levels.some((k) => drafts[k]?.edited) || inputsChanged()) {
    $("product").value = previousProduct;
    $("profile").value = preview.profile;
    modal("Leave this draft?", el("p", "Save your changes first to keep them in this profile."));
    $("actions").append(
      btn("Keep editing", close),
      btn(
        "Discard and switch",
        () => {
          $("product").value = product;
          return load();
        },
        "primary",
      ),
    );
  } else run(load);
}
$("product").onchange = () => switchProfile($("product").value, "general");
$("profile").onchange = () => switchProfile($("product").value, $("profile").value);
$("new").onclick = () => {
  const label = el("label", "Profile name"),
    input = el("input");
  input.placeholder = "e.g. Onboarding review";
  input.maxLength = 63;
  label.append(input);
  modal("New session profile", label);
  const create = btn(
    "Create draft",
    () => {
      const slug = input.value
        .trim()
        .toLowerCase()
        .replace(/[\s_]+/g, "-");
      if (!/^[a-z0-9][a-z0-9-]*$/.test(slug)) throw new Error("Use letters, numbers or hyphens.");
      if (preview.profiles.includes(slug)) throw new Error("That profile already exists.");
      close();
      switchProfile($("product").value, slug);
    },
    "primary",
  );
  input.onkeydown = (e) => {
    if (e.key === "Enter") create.click();
  };
  $("actions").append(el("span", "", "spacer"), btn("Cancel", close), create);
  input.focus();
};
function inputsChanged() {
  return (
    preview &&
    ($("objective").value.trim() !== preview.objective || $("build").value.trim() !== preview.build)
  );
}
async function refresh() {
  await loadProfile(preview.profile, $("objective").value, $("build").value, true);
}
$("refresh").onclick = () =>
  run(async () => {
    await refresh();
    notify("Source check complete.");
  });
$("save").onclick = () =>
  run(async () => {
    if (inputsChanged()) await refresh();
    loading(true);
    try {
      const selected = choices();
      const next = await rpc("save", selected);
      selected.include.forEach((k) => (drafts[k].edited = false));
      useProfile(next, true);
      notify("Selected briefs saved locally.");
    } finally {
      loading(false);
    }
  });
$("provider").onchange = () => {
  $("textProvider").value = $("provider").value;
  if (preview) renderBriefs();
  else routing();
};
$("visual").onchange = routing;
$("textProvider").onchange = () => (preview ? renderBriefs() : routing());
async function readyToStart() {
  validateResearch();
  if (!inputsChanged()) return true;
  await refresh();
  if (drafts.session.use && (drafts.session.edited || preview.briefs.session.conflicts.length)) {
    notify("Your session brief has manual edits. Check the objective before starting.");
    editBrief("session");
    return false;
  }
  return true;
}
export { initialise, routing, busy, loading, choices, readyToStart };
