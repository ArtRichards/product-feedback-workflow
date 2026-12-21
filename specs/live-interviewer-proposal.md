I think we've arrived at a much clearer definition of what this application should be.

**A product-aware research companion that watches, listens, remembers and occasionally asks an intelligent question.** It should be comfortable remaining completely silent for several minutes while you work through an idea.

I'd design the architecture around that behaviour, with GPT‑Live as the primary implementation and Gemini as an alternative provider.

There are some important differences between their APIs that we can accommodate without compromising the GPT experience.

# 1. Proposed architecture

I'd separate the application into independent components responsible for conversation, understanding, knowledge, recording and subsequent analysis.

```mermaid
flowchart TB
    subgraph Browser["Browser application"]
        UI["Session controls & context editor"]
        MIC["Microphone"]
        SCR["Screen sharing"]
        OUT["Audio playback"]
    end

    subgraph Providers["Live provider adapters"]
        GPT["OpenAI GPT-Live-1.2"]
        GEM["Gemini Live Duplex 1"]
    end

    subgraph Core["Shared interview engine"]
        CTRL["Session controller"]
        POLICY["Conversation policy"]
        MEMORY["Working memory"]
        TOOLS["Research & retrieval"]
        NOTES["Observation recorder"]
    end

    subgraph Knowledge["Product knowledge"]
        BRIEF["Level 1 · Product brief"]
        SESSION["Level 2 · Session brief"]
        INDEX["Level 4 · Local knowledge index"]
        DOCS["Specs · Business docs · Tickets · Code"]
    end

    subgraph Offline["After the session"]
        EVIDENCE["Transcript · Notes · Screenshots"]
        REPORT["Product feedback workflow"]
    end

    MIC --> Providers
    SCR --> Providers
    Providers --> POLICY
    POLICY --> OUT
    UI --> CTRL
    CTRL <--> Providers
    CTRL <--> MEMORY
    CTRL <--> TOOLS
    CTRL --> NOTES
    BRIEF --> CTRL
    SESSION --> CTRL
    TOOLS <--> INDEX
    DOCS --> INDEX
    NOTES --> EVIDENCE
    SCR --> EVIDENCE
    EVIDENCE --> REPORT
    INDEX --> REPORT
```

The application would own the interview state, context, evidence, tools and behavioural rules.

The selected provider would manage the live audiovisual conversation.

This also gives us the flexibility to change the live model, research model and post-processing model independently in the future.

# 2. Taking advantage of GPT's different streams

This is where GPT‑Live becomes particularly interesting.

OpenAI supports a direct WebRTC connection between the browser and the model, alongside a separate server-side connection to the same live session. It also supports independent delegation, transcript events, silent context updates and spoken updates.

I'd take advantage of these facilities explicitly.

| Stream or channel | Purpose | Behaviour |
|---|---|---|
| Microphone audio | Understand what you're saying | Continuous |
| Screen video | Understand what you're doing | Continuous while shared |
| Assistant audio | Answers and clarification | Selectively played |
| User transcript | Capture your feedback | Continuous |
| Assistant transcript | Record interviewer contributions | Independent of user transcript |
| Background delegation | Research and reasoning | Asynchronous |
| Silent context | Supply relevant facts and corrections | Only when useful |
| Spoken updates | Deliver requested results | Explicitly controlled |
| Local evidence | Preserve screenshots and observations | Independent of conversation |

OpenAI provides distinct events for injecting information into a live conversation.

| GPT‑Live event | Our usage |
|---|---|
| `session.thinking.append` | Quietly provide a relevant fact or working memory update |
| `session.instructions.append` | Change interviewer behaviour or mode |
| `session.commentary.append` | Provide something the interviewer should say aloud |
| `session.input_transcript.delta` | Capture user speech |
| `session.output_transcript.delta` | Capture interviewer speech |
| `session.delegation.created` | Initiate background work |

The distinction between silent context and spoken updates is particularly valuable for us.

For example, the backend could discover that an issue is already covered by an upcoming milestone and quietly inform the interviewer. It doesn't need to interrupt you to announce that discovery.

OpenAI documents these capabilities in its [session management guide](https://developers.openai.com/api/docs/guides/live-conversations), [server-side controls](https://developers.openai.com/api/docs/guides/voice-server-controls?api=live) and [delegation guide](https://developers.openai.com/api/docs/guides/live-delegation).

## Three independent activities

I'd structure the live experience around three activities running concurrently.

### A. Conversation

**Model:** GPT‑Live‑1.2

Responsible for:

- Watching the screen.
- Understanding spoken feedback.
- Answering direct questions.
- Recognising genuine ambiguity.
- Asking occasional clarifying questions.
- Following changes of direction.

It receives a small amount of carefully selected information.

### B. Observation and memory

**Model:** A configurable, lightweight, conventional LLM.

Responsible for:

- Identifying distinct observations in the transcript.
- Maintaining the current workflow and issue.
- Extracting requested changes.
- Associating clarifications with previous observations.
- Recognising decisions.
- Identifying unanswered questions.
- Requesting and associating screenshots.

This would run asynchronously against meaningful transcript segments, with relevant screenshots when needed, even when the conversational model says absolutely nothing.

I consider this an important improvement over our existing implementation. Currently, we're relying heavily on the conversational model to remember to call the note-taking tools.

### C. Research

**Model:** A configurable conventional LLM with access to local tools.

Responsible for:

- Investigating product behaviour.
- Searching specifications.
- Checking confirmed product promises.
- Identifying relevant previous feedback.
- Looking at source code when justified.
- Returning concise, grounded answers.

It would receive a specific research question, relevant working memory and access to the knowledge index.

It would have a separate context budget from the interviewer.

The observation and research activities could initially share the same underlying text model, with different instructions and independent requests.

# 3. Making the interviewer genuinely quiet

I think this is probably the most important behavioural requirement.

Both OpenAI and Google provide some control over this, although neither provider's prompting controls alone guarantee silence.

OpenAI supports `speech_eagerness: "low"`. Google supports prompt-based controls for reducing interruptions and conversational acknowledgements, but its [Duplex documentation](https://aistudio.google.com/docs/live-api/duplex) explicitly describes those controls as best-effort.

I'd therefore implement three layers.

### Layer A — Interviewer instructions

Something along these lines:

> You are accompanying the user while they explore and evaluate their product.
>
> Listening and observing are your primary activities.
>
> Silence is normal. The user may be navigating, reading, thinking, experimenting or developing an idea aloud.
>
> Do not interpret a pause as an invitation to speak.
>
> Do not provide routine acknowledgements, encouragement, commentary or summaries.
>
> Speak when the user asks you a question, explicitly invites your opinion, or when an important ambiguity prevents you from understanding their feedback.
>
> Allow the user to finish developing their idea before asking a question.
>
> Ask one short question, then wait.
>
> If uncertain whether to speak, remain silent.

I'd remove the existing automatic greeting instruction too.

### Layer B — Provider configuration

- Low speech eagerness.
- Minimal conversational acknowledgements.
- No automatic research announcements.
- No unsolicited screen narration.
- Restrained interruption behaviour.

### Layer C — Application-controlled speech

We should retain control over whether generated audio actually reaches your speakers.

The application would maintain a speaking policy and support a strict listening mode where unsolicited playback is suppressed.

We would need to distinguish generated speech from audio actually played to you when recording the conversation. OpenAI's [playback control documentation](https://developers.openai.com/api/docs/guides/voice-server-controls?api=live) covers this distinction.

The normal, quiet interviewer would still use conversational judgement. Strict listening would provide a stronger guarantee whenever you want it, at the cost of some conversational spontaneity.

## When should it speak?

| Situation | Expected behaviour |
|---|---|
| You're navigating silently | Remain silent |
| You're reading something | Remain silent |
| You pause halfway through an idea | Remain silent |
| You describe a clear problem | Record silently |
| You describe a clear requested change | Record silently |
| You make several related observations | Capture and connect them silently |
| You say something ambiguous that may resolve itself | Wait |
| You finish describing an important but unclear requirement | Ask one focused question |
| You ask a direct question | Answer |
| You ask for an opinion | Offer an opinion |
| You interrupt its answer | Yield |
| A background lookup finishes | Remain silent unless you requested the answer |

I'd also introduce **pending clarification questions**. The interviewer can accumulate questions without immediately asking them.

You could then say:

> Have you got any questions about what I've just shown you?

And it would bring up the most useful outstanding clarification.

# 4. Interview modes and speaking frequency

I'd separate these into two independent settings.

A design review can still be quiet. A product discovery session can still be led primarily by you.

## Interview mode

| Mode | Purpose |
|---|---|
| **Feedback capture** | Understand problems, requests, frustrations and decisions |
| **Product discovery** | Explore underlying needs, business value and use cases |
| **Design review** | Evaluate decisions, challenge assumptions and suggest alternatives |

## Speaking frequency

| Setting | Behaviour |
|---|---|
| **Listen only** | Record silently until explicitly invited to speak |
| **Quiet** | Answer questions and clarify important ambiguity |
| **Conversational** | Engage in a natural research discussion |
| **Proactive** | Actively identify opportunities, issues and questions |

**My suggested defaults are Feedback capture + Quiet**, with the product researcher role we've agreed on.

You should be able to switch modes both through the UI and verbally.

For example:

- “Just listen for a while.”
- “What do you think about this?”
- “Let's switch into design review.”
- “Challenge my thinking on this.”
- “Okay, back to taking feedback.”
- “What questions do you still have?”

A one-off request for an opinion should allow a single contribution and then return to the previous behaviour.

# 5. Context generation, storage and management

I agree that Levels 1 and 2 should be generated automatically when missing, reviewed for freshness every session, editable and reusable.

I'd make this a standalone capability shared by the UI, CLI and skill.

## Level 1 — Product brief

A persistent profile belonging to a product.

Generated from appropriate sources such as:

- Product baseline.
- Project charter.
- Business and strategy documentation.
- Product foundations.
- Use-case documentation.
- Design principles.
- Relevant existing product descriptions.

I'd suggest a target of **500–900 tokens**.

The generated brief would have a consistent structure.

| Section | Contents |
|---|---|
| Product overview | What it is and what it does |
| Business context | Business model, commercial objectives and value |
| Customers and users | Buyers, users and stakeholders |
| Core problems | Problems the product exists to solve |
| Primary use cases | Important workflows and intended outcomes |
| Product commitments | Confirmed promises and principles |
| Domain vocabulary | Terms the interviewer needs to understand |
| Boundaries | Explicit exclusions and unresolved assumptions |

Each section would retain source references separately from the compact text supplied to the interviewer.

## Level 2 — Session brief

A reusable profile describing a particular type of review, with session-specific details.

For example, the same product might have saved briefs for:

- First-time onboarding.
- Existing customer experience.
- Dashboard usability.
- New feature review.
- Administrative workflows.
- General product walkthrough.

These could be generated from the product brief, selected project or milestone, current build information and a short description of what you want to explore.

I'd target **150–300 tokens**.

If we don't know your objective, the generator should leave it open or provide a general walkthrough brief. It shouldn't invent a purpose.

## Context lifecycle

```mermaid
flowchart TD
    A["Select product and session"] --> B["Check saved briefs"]
    B --> C{"Available?"}
    C -->|No| D["Generate draft"]
    C -->|Yes| E["Check relevant source changes"]
    E --> F{"Changed?"}
    F -->|No| G["Reuse saved version"]
    F -->|Yes| H["Generate proposed updates"]
    D --> I["Preview and edit"]
    H --> I
    G --> I
    I --> J["Select context to use"]
    J --> K["Pin versions for live session"]
```

### Keeping the context current

On every session, check:

- Whether source documents have changed.
- Whether relevant documents were added or removed.
- Whether the selected project or build has changed.
- Whether the product brief has been updated.
- Whether the generation instructions have changed.

I'd use content fingerprints for this.

Unchanged sources would require no LLM generation call. Changed sources would trigger a proposed refresh of relevant sections.

**Manual refinements must be preserved.** We should retain both the generated version and your edited version so we can identify changes and offer a diff where necessary.

Once a session starts, its selected briefs should remain fixed unless you explicitly change them. Reconnecting should restore the same versions.

## Suggested storage

I'd keep product-specific information outside the public repository, alongside each product's private context manifest.

```text
product-feedback/
├── live-context.json
├── context/
│   ├── product-brief.md
│   ├── product-brief.meta.json
│   ├── session-briefs/
│   │   ├── general-walkthrough.md
│   │   ├── onboarding.md
│   │   └── design-review.md
│   └── history/
└── sessions/
    └── live-2026-12-21_143000/
        ├── session.json
        ├── working-memory.json
        ├── live-transcript.md
        ├── live-observations.md
        ├── live-notes.json
        ├── live-events.jsonl
        └── frames/
```

Markdown makes the briefs easy to read and manually edit outside the application.

The metadata would maintain source references, versions, generation dates, fingerprints and manual changes.

# 6. A skill for preparing the interview

I'd propose a companion skill called **`prepare-live-interview`**, distributed alongside the existing `product-feedback-workflow` skill in your personal skill marketplace.

It would use the same context management scripts as the browser application.

You could invoke it conversationally.

> Prepare a live feedback interview for Indexter. We're going to review the onboarding experience and the first project creation workflow.

The skill would:

1. Locate the product repository and existing private context configuration.
2. Discover relevant product and business documentation.
3. Identify existing product and session briefs.
4. Check whether they're current.
5. Generate missing context or propose updates.
6. Present the resulting briefs for review.
7. Save the selected versions.
8. Optionally launch the interviewer with the appropriate configuration.

Other useful requests might include:

> Refresh the product brief using our latest charter and use cases.

> Prepare a design review of the features introduced in milestone 12.

> Show me what context the interviewer will have before we start.

> Create a new session brief focused on the experience of an administrator.

The browser needs to be capable of doing all of this independently as well.

The skill would be a convenient additional interface into the same functionality.

# 7. Proposed browser UI

I'd introduce a preparation screen before entering the live interview.

### Session preparation

```text
┌─────────────────────────────────────────────────────────────┐
│  Live Interviewer                                           │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  Product          [ Indexter                         ▾ ]    │
│  Session          [ Onboarding review                ▾ ]    │
│                                                             │
│  PRODUCT CONTEXT                         Current  ✓         │
│  ☑ Include product brief                    742 tokens      │
│                                                             │
│  Product overview, business model, primary users,            │
│  core workflows and confirmed product commitments...         │
│                                                             │
│  [ View ]  [ Edit ]  [ Refresh ]  [ Sources ]               │
│                                                             │
│  SESSION CONTEXT                         Updated  ●         │
│  ☑ Include session brief                    218 tokens      │
│                                                             │
│  Review the initial onboarding experience and first         │
│  project creation workflow...                               │
│                                                             │
│  [ View ]  [ Edit ]  [ Review changes ]  [ New ]            │
│                                                             │
│  KNOWLEDGE AVAILABLE ON DEMAND                               │
│  ☑ Specifications     ☑ Product documentation              │
│  ☑ Prior feedback     ☑ Source code                         │
│                                                             │
│  Provider         [ OpenAI GPT-Live-1.2              ▾ ]    │
│  Interview mode   [ Feedback capture                 ▾ ]    │
│  Speaking         [ Quiet                            ▾ ]    │
│                                                             │
│  Selected product context                  960 tokens       │
│                                                             │
│                   [ Start interview ]                       │
└─────────────────────────────────────────────────────────────┘
```

The token counts here are illustrative.

During the session, I'd prioritise a compact control panel that you can keep alongside the product you're reviewing.

```text
┌──────────────────────────────────────────────┐
│  ● Listening                   00:14:32      │
│  GPT-Live-1.2 · Feedback capture · Quiet     │
├──────────────────────────────────────────────┤
│  Current focus                               │
│  First project creation                      │
│                                              │
│  12 observations     3 open questions        │
│   2 decisions       14 screenshots           │
│                                              │
│  Latest observation                          │
│  V012  Unclear project name requirements     │
│                                              │
│  [ Notes ] [ Questions ] [ Context ]         │
│                                              │
│  [ Ask ] [ Listen only ] [ Capture still ]   │
│                                              │
│  [ Privacy pause ]          [ End & save ]   │
└──────────────────────────────────────────────┘
```

I'd particularly like the UI to show what the interviewer currently understands, what context was retrieved and which questions remain unresolved. That would make it much easier to diagnose future cases where the model loses track.

# 8. Keeping Gemini compatibility

The important architectural decision is to define provider adapters around capabilities.

We shouldn't assume that both providers offer identical controls.

| Capability | GPT‑Live‑1.2 | Gemini Live Duplex 1 |
|---|---|---|
| Full-duplex audio | Yes | Yes |
| Browser WebRTC | Yes | Yes |
| Screen sharing | Yes | Yes, 1 FPS vision |
| Overlapping transcripts | Yes | Yes |
| Asynchronous background work | Delegation | Function calling |
| Silent initial context | Yes | Yes |
| Silent mid-session context injection | Supported | Limited to supported mechanisms such as tool results |
| Mid-session instruction changes | Append instructions | Restricted |
| Speech eagerness control | Dedicated parameter | Prompt-based steering |
| Independent server-side control connection | Supported | Different integration model |
| Application-managed evidence and memory | Yes | Yes |

Google's current [Live Interactions documentation](https://aistudio.google.com/docs/live-api/live-interactions) confirms that Duplex 1 supports silent history at creation but doesn't accept discrete text turns during an active session. It also restricts updates to system instructions.

That affects how we implement dynamic context and mode switching.

For GPT, we can directly supply small silent updates while the conversation continues.

For Gemini, we would maintain that information in the application, expose it through appropriate tool responses, and use compact session restoration when a new connection is required.

We should also preserve the existing Gemini WebSocket implementation initially. WebRTC support can be added subsequently.

## Proposed code structure

```text
scripts/
├── start_live.sh
├── live_session.py
│
└── live/
    ├── core/
    │   ├── session.py
    │   ├── events.py
    │   ├── conversation_policy.py
    │   └── working_memory.py
    │
    ├── providers/
    │   ├── base.py
    │   ├── openai_live.py
    │   ├── gemini_duplex.py
    │   └── gemini_bidi.py
    │
    ├── context/
    │   ├── manifest.py
    │   ├── profiles.py
    │   ├── generate.py
    │   ├── freshness.py
    │   └── index.py
    │
    ├── workers/
    │   ├── observer.py
    │   └── researcher.py
    │
    ├── tools/
    │   ├── product.py
    │   ├── specifications.py
    │   ├── feedback.py
    │   └── code.py
    │
    ├── storage/
    │   ├── observations.py
    │   ├── evidence.py
    │   └── transcripts.py
    │
    └── ui/
        ├── index.html
        ├── session.js
        └── providers/
```

The provider interface would expose shared operations for starting, stopping, receiving transcripts, handling background requests, controlling playback and restoring sessions.

Provider-specific capabilities would remain available through explicit capability declarations.

I'd also ensure that selecting OpenAI doesn't require Google credentials or dependencies, and vice versa. The application should never silently switch providers and send your data somewhere else.

# 9. Post-session processing

We're aligned on this.

Once the session ends, the live interviewer's responsibility is finished.

A conventional LLM can then run the existing product-feedback process using:

- The complete transcript.
- Structured observations.
- Captured screenshots.
- Decisions.
- Outstanding questions.
- Relevant product context.
- Product specifications and prior reports.

This is where I'd perform deeper code investigation, historical ticket matching, deduplication, verification, prioritisation and report generation.

We could support an **Analyse session** button as well as running the existing skill later from Codex.

I'd preserve the existing report format and evidence standards.

# 10. Suggested implementation milestones

Given the complexity, I'd implement this on `feat/openai-live-interviewer` in stages.

| Milestone | Scope |
|---|---|
| **1. Shared foundations** | Extract provider-independent session management, fix existing recording bugs, preserve Gemini compatibility |
| **2. Context management** | Product and session briefs, generation, storage, freshness checking and editing |
| **3. GPT‑Live integration** | WebRTC, server-side connection, transcripts, screen sharing and audio controls |
| **4. Quiet interviewer** | Speaking policy, interview modes, verbal switching and pending questions |
| **5. Background intelligence** | Independent observer, working memory, research delegation and bounded retrieval |
| **6. Preparation UI and skill** | Profile management, context previews, companion skill and launch workflow |
| **7. Reporting integration** | Evidence handoff to the existing feedback process and cross-provider validation |

## One additional recommendation

I'd introduce a small behavioural evaluation suite alongside the implementation.

For example, we could evaluate whether the interviewer:

- Remains silent during 60 seconds of navigation.
- Allows a ten-second pause in the middle of an idea.
- Records three separate observations without interrupting.
- Remembers a correction made ten minutes earlier.
- Retrieves relevant information without bringing unrelated material into the conversation.
- Recovers the current issue after reconnecting.
- Returns to quiet mode after answering a requested design question.

These are the behaviours that will ultimately determine whether the application feels useful.

---

**The main architectural change I'd advocate is the independent background observer.** It allows the interviewer to remain genuinely quiet while the application continues doing useful work, preserving evidence and developing an understanding of what you're communicating.

It also gives us much greater independence from the capabilities and quirks of individual live models.

I've kept everything at the design stage. No branches, files or configurations have been changed.
