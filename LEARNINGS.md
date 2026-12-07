# LEARNINGS.md

Conventions, decisions, and hard-won lessons from building PhoenixQA.
Carried across all repos in the ecosystem.

**This file is the project's chronological journal** — problem → analysis
→ decision → implementation → test → conclusion, sprint by sprint. It's
intentionally kept this way even as it grows long, because the sequence
itself is part of the value: it shows the actual thinking process, not
just a list of outcomes.

**For fast lookup by topic instead of by sprint**, see the thematic
indexes in `docs/`:
- [`docs/gaps.md`](docs/gaps.md) — all numbered architectural gaps, status at a glance
- [`docs/architecture-decisions.md`](docs/architecture-decisions.md) — key decisions, grouped by area
- [`docs/known-limitations.md`](docs/known-limitations.md) — what's deliberately incomplete or fragile right now
- [`docs/future-ideas.md`](docs/future-ideas.md) — brainstormed possibilities, deliberately deferred
- [`docs/testing-strategy.md`](docs/testing-strategy.md) — quality strategy for PhoenixQA itself: unit/integration/e2e/regression-benchmark/non-functional, plan vs actual state
- [`docs/research_hypotheses.md`](docs/research_hypotheses.md) — the project's open empirical questions in one place (does an LLM outperform a heuristic, is confidence correlated with correctness, etc.), each pointing back to where it was raised and where it stands

Each index entry is a short summary + pointer back here — full reasoning
always lives in this file, never duplicated.

---

## Sprint 0

### Project structure
- Mirrors defect-pilot conventions: same folder layout, same `.env.example` pattern, same dual-provider AI abstraction
- `config/settings.py` is the single source of truth — no scattered `os.getenv()` calls
- `__init__.py` in every package — avoids mysterious import errors later

### AI Provider pattern
- `BaseProvider` (ABC) → `AnthropicProvider` / `OllamaProvider` → `provider_factory.get_provider(settings)`
- Switching providers = change one env var, zero code changes
- `HealingContext` and `HealingProposal` are dataclasses — structured, typed, LLM-agnostic

### BasePage healing hooks
- `healing=False` by default — opt-in per call, not opt-out
- Healing wired at method level (`click`, `fill`) not test level — transparent to test authors
- `NotImplementedError` stubs are intentional — better than silent no-ops

### Chaos App decision
- Must be built in-house — public sites too stable, rate-limited, or auth-walled
- React/Vite chosen for ecosystem familiarity and easy DOM manipulation
- Chaos levels: LOW / MEDIUM / HIGH / CHAOS — configurable, deterministic enough to write tests against

---

## Sprint 1 (pre-coding pivot)

### Pivot: Chaos App reframed as a Benchmark Environment

Originally planned as "React app with 4 randomized chaos mechanisms." Community
feedback (GitHub comment review) pushed this further — and the pivot is worth
recording because it changes both the architecture and the value proposition
of the whole project.

**Before:** 4 chaos mechanisms, CHAOS level = "all 4 at once," no stated
methodology for *why* each level exists.

**After:** Each level isolates a variable and answers a specific research
question. This turns Chaos App from "randomized weirdness" into a controlled
experiment — directly reusing risk-based testing thinking (same instinct as
ISTQB risk analysis: isolate one variable, observe one failure mode).

| Level  | Mechanisms (cumulative)                          | Research question |
|--------|---------------------------------------------------|--------------------|
| LOW    | selector rotation                                  | Does the test survive a selector rename? |
| MEDIUM | + DOM structure mutation                           | Does the test survive a UI refactor? |
| HIGH   | + async delay                                      | Does the test survive a refactor + timing issues? |
| CHAOS  | + shadow DOM                                       | Can the healer find the element regardless of implementation? |

**Key correction:** the 4th mechanism — DOM structure mutation (e.g. wrapping
`<button>` in an extra `<div>`, or `<form>` in a `<section>`) — had been
mentioned in architecture diagrams but was missing from the explicit level
breakdown. This is one of the most common real-world causes of brittle XPath
failures, so it's promoted from "one of four mechanisms" to its own dedicated
level (MEDIUM), since it represents a fundamentally different failure mode
than selector renaming.

### Pivot: project framed as a benchmark, not just a framework

End goal of Sprint 7 is no longer just "self-training loop exists." The
target deliverable is a **measurable effectiveness report**:

| Chaos Level | Tests | Pass Before Heal | Pass After Heal |
|-------------|-------|-------------------|-------------------|
| LOW         | 100   | ~72%              | ~98%              |
| MEDIUM      | 100   | ~51%              | ~95%              |
| HIGH        | 100   | ~29%              | ~90%              |
| CHAOS       | 100   | ~11%              | ~82%              |

(Numbers above are illustrative targets, not real data yet — first real run
happens once Healer ships in Sprint 4/5.)

This reframes the whole repo: not "Playwright + a sample app" (the most common
shape of QA portfolio repos), but a **Self-Healing Test Framework Benchmark
Environment** — closer to an R&D measurement tool than a tutorial project.
Sprint 7 scope grows accordingly: needs a benchmark runner that executes the
full suite per chaos level, with healing on/off, and aggregates results into
this table.

### Refinement: chaos levels as dict, not mechanism count

Initial pivot wrote levels as "LOW = 1 mechanism, CHAOS = 4 mechanisms" —
still implicitly coupled level to *count*. Corrected to an explicit dict:

```python
CHAOS_LEVELS = {
    "LOW": ["selector_rotation"],
    "MEDIUM": ["selector_rotation", "dom_mutation"],
    "HIGH": ["selector_rotation", "dom_mutation", "async_delay"],
    "CHAOS": ["selector_rotation", "dom_mutation", "async_delay", "shadow_dom"],
}
```

Reasoning: a level represents a **research scenario**, not a quantity of
chaos. The moment a 5th mechanism gets added (e.g. `a11y_noise`,
`locale_switch`, `feature_flags` — plausible future additions), a
count-based model breaks immediately. A dict model doesn't care how many
mechanisms exist; it only cares which ones belong to which named scenario.

### Refinement: mechanism realism ranking

Not all 4 mechanisms are equally representative of real-world failures.
Ranked by how often each actually causes test breakage in production
frontends:

| Mechanism         | Realism | Why |
|-------------------|---------|-----|
| DOM Mutation      | 10/10   | Any UI library refactor, wrapper changes, component migrations |
| Selector Rotation | 9/10    | Classic — renamed class/id/data-testid |
| Async Delay       | 8/10    | Lazy loading, animations, network-dependent rendering |
| Shadow DOM        | 5/10    | Real but narrower — mostly Web Components / LWC-style platforms |

Consequence: mechanisms are not equal in scope. DOM Mutation deserves the
most internal variants (wrap in extra element, change tag type, change
nesting depth, reorder siblings) since it's the highest-realism failure
mode. Shadow DOM can stay a simpler single-variant toggle — it's real, but
narrower in applicability.

Structural decision: each mechanism gets its own module under `chaos/`:
```
chaos/
├── selector_rotation.py
├── dom_mutation.py     ← gets the most internal complexity
├── async_delay.py
└── shadow_dom.py
```

### Refinement: Shadow DOM decoupled from CHAOS_LEVELS — becomes an orthogonal flag

Realism ranking above (5/10 vs 8-10/10 for the rest) raised a structural
question: should Shadow DOM be the "top" of a linear chaos progression, or
is it a fundamentally different *kind* of difficulty?

Decision: **orthogonal flag**, not a level. Shadow DOM isn't "more chaos" —
it's a different axis entirely (structural DOM access vs. selector/timing
volatility). Folding it into CHAOS_LEVELS as step 4 implied "harder than
async_delay," which isn't true — it's just *different*.

```python
CHAOS_LEVELS = {
    "LOW": ["selector_rotation"],
    "MEDIUM": ["selector_rotation", "dom_mutation"],
    "HIGH": ["selector_rotation", "dom_mutation", "async_delay"],
}

# Independent of chaos_level — combinable with any level
SHADOW_DOM_ENABLED = False  # env: SHADOW_DOM_ENABLED=true
```

This means a test run can be `HIGH + shadow_dom_enabled=true` — testing
"refactor + timing + structural access" as an explicit combination, rather
than forcing it to only exist at the top of one fixed ladder. Benchmark
runner in Sprint 7 gains a second dimension to report on: chaos_level ×
shadow_dom flag, instead of one flat list of 4 levels.

Consequence: `get_mechanisms_for_level()` returns only the level's list;
shadow DOM is checked separately via the flag, not included in that list.
`CHAOS` as a level name is retired — `HIGH` becomes the ceiling of the
linear progression, and shadow DOM rides on top of any level via the flag.



Beyond just `chaos_level`, tests and the future benchmark runner need a
single source of truth for "what mechanisms are actually active right now."

```python
active_mechanisms = get_mechanisms_for_level(chaos_level)
```

This closes the loop into Sprint 7 for free: the benchmark runner iterates
`CHAOS_LEVELS`, calls this helper, runs the suite, and already has the
mechanism list to log alongside the pass rate — no separate bookkeeping
needed.

---

### Verified: selector_rotation works as designed (manual browser check)

First real confirmation that code matches design, not just "compiles."

In browser DevTools, inspected `[id="chaos-username"]` across two page
reloads:
- Reload 1: `data-testid="username-h1fz"`
- Reload 2: `data-testid="username-rwp4"`

Confirms: suffix is stable within a single mount (doesn't change per
keystroke, thanks to `useMemo`), but rotates on every fresh mount. This is
exactly the failure mode the whole project exists to fix — a hardcoded
`[data-testid="username"]` locator (as used in `ChaosLoginPage.py`) will
never match anything on this app, because that exact attribute value never
exists standalone, only with a rotating suffix attached.

---

## Sprint 2 (pre-coding) — Major scope decision: FailureType classification

### Gap analysis before writing code

Before implementing Context Collector, four architectural gaps were
identified by reviewing the roadmap critically:

1. **No definition of "healing correctness"** — test passing after a fix
   ≠ fix is actually correct (e.g. LLM changes `[data-testid='save']` to
   `button`, test passes, but clicks the wrong button if multiple buttons
   exist). Affects Sprint 6 (Healing History schema) — must be resolved
   before that schema is designed, not before Sprint 2.
2. **No confidence score in the pipeline** — actually already planned:
   `HealingProposal.confidence: float` exists in `base_provider.py` since
   Sprint 0. Not a gap, just not yet implemented (lands in Sprint 3).
3. **No post-heal business-level validation** — "selector exists" ≠
   "business action succeeded" (click(save) should also verify a toast
   appeared / record persisted / URL changed, not just that the click
   didn't throw). Naturally belongs to Sprint 4/5 (Safe/Autonomous Mode) —
   can't be built before there's a fix to validate.
4. **Scope question: "selector healer" vs "UI automation healer"** — see
   below. This is the one gap that required a decision BEFORE Sprint 2
   code, because it changes the shape of `HealingContext` itself.

Gaps 1-3 are tracked but don't block Sprint 2 — they're naturally
sequenced into later sprints by the existing roadmap. Gap 4 required
immediate resolution.

### Decision: FailureType classification — selector vs timing vs visibility vs detachment

Real-world input (13+ years across telco/banking, recent hands-on
Salesforce Lightning experience): the MOST COMMON real enterprise SPA
failure is NOT a renamed selector — it's **timing-related**:

- **Detached from DOM**: element is found, but Lightning re-renders the
  component between `find` and `click` — the element reference becomes
  stale mid-action. Different failure mechanism than "never existed."
- **Spinner/render race**: network call finishes, but frontend hasn't
  finished re-rendering yet — element exists but isn't actionable.
- **Not visible**: element is in the DOM but hidden behind an overlay,
  spinner, or not-yet-expanded section.

This means "selector healer" (current architecture — Context Collector
designed in this sprint) and "UI automation healer" (README's broader
framing) are NOT competing scopes to choose between — they're different
**categories of the same higher-level problem**: "test fails even though
the application is working correctly." Conflating them would have made
Sprint 2's Context Collector too narrow to be useful on the failure types
that actually dominate in production.

**Resolution — phased, not all-at-once:**

```python
class FailureType(Enum):
    SELECTOR_NOT_FOUND = "selector_not_found"   # element never existed with this selector
    DETACHED_FROM_DOM = "detached_from_dom"      # existed, framework removed it mid-action
    NOT_VISIBLE = "not_visible"                  # in DOM, but hidden (spinner, overlay)
    TIMEOUT_WAITING = "timeout_waiting"           # never reached an actionable state
```

Context Collector gets a classification step BEFORE context gathering:

```python
def collect_failure_context(page, error, original_code, broken_selector=None):
    failure_type = classify_playwright_error(error)
    # routes to a different context-gathering strategy per type —
    # semantic scoring (designed earlier this sprint) only applies to
    # SELECTOR_NOT_FOUND; other types need timing/render-state data instead
```

**Sprint 2 scope (decided): SELECTOR_NOT_FOUND only.** The semantic-scoring
algorithm designed earlier this sprint is fully built and verified
end-to-end (Collector → LLM Analyzer → Healer) for this one failure type
first. Reasoning: better to prove the full Sprint 2→3→4 pipeline works
correctly on one well-understood failure type than to spread effort thin
across four loosely-built ones.

**Explicitly NOT abandoned — tracked as required, not optional:**
DETACHED_FROM_DOM, NOT_VISIBLE, and TIMEOUT_WAITING handling MUST be built
later (their own sprint or folded into Sprint 3). This is the single
biggest scope expansion in the project's history — README and roadmap
both need to reflect it, since "self-healing for selectors" and
"self-healing for UI automation broadly" are different promises to make
to a reader.

**Consequence for Chaos App:** none of the current 4 chaos mechanisms
simulate DETACHED_FROM_DOM or render-race conditions. A future chaos
mechanism (e.g. "component remounts N ms after initial render" or
"element removed and re-added during an in-flight click") will likely be
needed once this expanded scope is actually implemented.



Considered two options for what Context Collector hands to the LLM:

**Full page HTML** — rejected for real enterprise targets (SAP, Salesforce,
CBS-style platforms). These generate enormous DOM trees (Lightning
components, Fiori re-renders). Full HTML is expensive in tokens, slow, and
— worse — dilutes signal. The failure has one specific cause in one specific
place; burying it in the whole page makes the LLM's job harder, not easier.

**Targeted subtree** — selected. But not naive "go N levels up from the
broken selector." Real strategy needs:
1. Don't search FOR the broken element (that's the thing that's missing) —
   search for the nearest STABLE reference point: a parent with a real
   `id`, ARIA role, or another `data-testid` likely to survive a refactor.
2. Walk UP toward landmarks, not down into children — the context that
   explains "what is this element" usually lives in a parent (form label,
   section heading), not in what the broken element itself contains.
3. MUST pierce Shadow DOM boundaries explicitly. `outerHTML` does not
   cross into a shadow root — for elements inside `<phoenix-chaos-shadow-host>`,
   the collector has to walk into `.shadowRoot` directly or it captures an
   empty host tag with nothing useful inside.
4. Dual limit: max depth AND max character count, whichever hits first.
   "Walk 3 levels up" sometimes lands on a single useful section, sometimes
   lands on `<div id="app-root">` with 500 children (the whole layout) —
   needs both guards, not just one.

### Refinement: scoring must start from the selector name, not DOM position

Initial subtree strategy ("walk up to nearest visible form/section") was
caught as flawed before any code was written — worth recording why, since
it's a subtle trap. With multiple forms on a page (e.g. a login form AND a
newsletter signup in a header), "first visible form" can land on something
completely unrelated to the broken selector. It would have looked like it
worked on Chaos App (single form per view) and silently produced garbage
context on any real multi-section enterprise page.

Corrected approach: start from the only real signal we actually have —
the broken selector's name itself.

1. **Tokenize the broken selector.** `[data-testid='username-ab12']` →
   `["username"]`. Random rotation suffixes (short alphanumeric tails like
   `ab12`, `rwp4`) must be filtered out — they're noise from our own
   `selectorRotation.js`, not signal.
2. **Score every element in the DOM** against those tokens, checking
   `data-testid`, `aria-label`, `name`, `placeholder`, `id`, `textContent`.
3. **Weighted scoring, not flat +1 per match.** An intentional test hook
   (`data-testid`) is a much stronger signal than an incidental text match
   (`textContent`):

   | Source        | Weight |
   |----------------|--------|
   | data-testid    | 5      |
   | aria-label     | 4      |
   | name           | 4      |
   | placeholder    | 3      |
   | id             | 2      |
   | textContent    | 1      |

   Example: `<input data-testid="username-rwp4">` scores 5; a coincidental
   `<label>Username</label>` scores 1 — a 5x gap instead of a tie, which
   flat scoring would have produced.
4. **Ties are kept, not arbitrarily broken.** If multiple elements score
   equally, all of them get included as candidates rather than picking one
   at random — the LLM gets real ambiguity to reason about instead of a
   silently wrong guess.
5. **Only THEN walk up** via `closest('form, section, [role]')` — from the
   best-scoring candidate, not from an arbitrary DOM position.
6. **Shadow DOM check moves to the END**, not the start. Originally planned
   to scan for all shadow hosts upfront "just in case." Corrected: score
   candidates first (now knowing what we're looking for), then check
   whether the winning candidate lives inside a shadow root — more
   precise, cheaper in tokens, since `document.querySelectorAll` never
   sees inside shadow roots anyway and a separate shadow-piercing pass is
   needed regardless.

### Known fragility, deliberately not fixed in Sprint 2: outerHTML re-matching

Scoring runs in one `page.evaluate()` call and returns `outerHTML` strings.
A second `page.evaluate()` then re-finds the "same" element by matching
that string — but identical elements (e.g. repeated table rows, two
buttons both rendering "Save") collide. Whichever matches first wins,
which may not be the one that was actually scored.

Not blocking Sprint 2 — Chaos App's current components don't yet trigger
this collision in practice. But explicitly tracked, since it's the kind of
bug that fails silently (looks like it works, quietly hands the LLM
context for the wrong element) rather than loudly:

```python
# TODO Sprint 3:
# Re-finding elements via outerHTML string match is fragile — identical
# elements collide (e.g. repeated table rows). Replace with: keep the
# Playwright ElementHandle (or a unique DOM ancestor path) from the SAME
# evaluate() call that scored it, instead of re-querying a second time.
```



Brainstormed idea, deliberately NOT in scope for Sprint 2 — recording so it
isn't lost.

Idea: instead of only collecting context reactively when a test FAILS,
also snapshot the locator + its DOM context whenever a test PASSES. This
gives the Healer a historical "last known good" reference to diff against,
instead of reconstructing context from scratch at failure time only.

Why this is appealing: a diff-based signal ("this selector used to point
to the 2nd input inside `.chaos-form`; now no exact match exists, but
there's an `<input>` in the same structural position with a different
suffix — high-confidence match") is qualitatively stronger than guessing
purely from the DOM at failure time.

Why this is NOT happening now: it changes `BasePage` from "healing is
opt-in at failure" to "logging is always-on for every test run," even
ones that never need healing. It also means the history database grows
unboundedly without a retention strategy (e.g. "keep only latest known-good
snapshot per locator," not full history of every run).

Why this isn't wasted scope creep: this isn't a 4th independent system —
it's a natural extension of `history_store.py` (Sprint 6), which already
exists to store healing decisions. Adding "also store baseline snapshots
on green runs" is deepening that one component, not adding a new one.
Revisit when Sprint 6 is actually being built.

**Precise framing for future comparison** (added after follow-up discussion):
this isn't just "should we add baseline snapshotting" — it's a genuine
architectural fork worth measuring, not guessing about:

```
Approach A (current plan):  DOM → LLM → fix
Approach B (future option): historical fingerprint + current DOM → LLM → fix
```

The Healing Benchmark Runner (Sprint 7) is what makes this comparison real
instead of a hunch — once it exists, both approaches can be run through
the same Pass Before/After Heal table, per chaos level, and the question
becomes answerable with numbers: does the historical fingerprint produce
a measurably higher heal rate, or just more complexity for the same
outcome? Don't implement Approach B until Approach A has a benchmark
baseline to compare against.

---

### Major gap analysis: four architectural gaps identified before writing Sprint 2 code

Before implementing the Context Collector pseudo-code above, a deeper
review surfaced four gaps in the project's architecture. Recording all
four and how each was resolved or deferred — this is the most consequential
planning discussion so far, since one of the four gaps changes the shape
of `HealingContext` itself.

**Gap #1 — No formal definition of "healing correctness."**
Roadmap currently implicitly assumes: LLM proposes fix → test passes →
success. But "test passes" ≠ "fix is correct." Example: original selector
targeted a specific Save button; LLM widens it to a generic `button`
selector; test technically passes but now clicks the wrong element. Without
a definition of *correctness* (not just *pass rate*), all downstream
metrics (success rate, healing rate, benchmark results, self-training
signal) are measuring the wrong thing — could show "90% healed" while only
"30% actually correct."
Status: **not blocking Sprint 2.** Context Collector gathers data
regardless of how correctness gets defined later. But this MUST be
resolved before Sprint 6 (Healing History schema needs a place to record
correctness, not just pass/fail).

**Gap #2 — No confidence score in the LLM response structure.**
Safe Mode and Autonomous Mode both need a confidence signal to route
decisions (e.g. 95% → auto-apply, 60% → human review, 20% → reject).
Status: **already scaffolded.** `HealingProposal.confidence: float` exists
in `base_provider.py` since Sprint 0 — this isn't a missing gap, it's an
unimplemented field waiting for Sprint 3 (LLM Analyzer) to actually
populate it meaningfully.

**Gap #3 — No validation of business-level success after applying a fix.**
Current plan: apply fix → re-run → green. But "selector now resolves" is
not the same as "the intended action actually happened." Example: `click(save)`
succeeding at the DOM level doesn't confirm a toast appeared, a record was
saved, or the URL changed — i.e. selector existing ≠ business action
succeeding.
Status: **not blocking Sprint 2.** Logically can't be built before Sprint
4/5 (Safe/Autonomous Mode) exist to apply fixes in the first place — but
explicitly tracked as required scope for those sprints, not an afterthought.

**Gap #4 — Scope ambiguity: "selector healer" vs "UI automation healer."**
This was the one gap that DOES block Sprint 2, because it changes the
shape of `HealingContext` before any code gets written.

Architecture so far (Chaos App mechanisms, Context Collector pseudo-code)
implicitly assumes the failure mode is always "selector doesn't resolve."
But real enterprise SPAs (confirmed against direct Salesforce Lightning
experience) most commonly fail differently — not selector renaming, but
**timing**: an element is found, then detaches from the DOM mid-action
because the framework re-renders the component between `find` and `click`;
or a spinner disappears but the component hasn't finished re-rendering; or
a network call completes before the frontend finishes drawing the result.
These are categorically different failures (`StaleElementReference`-style,
not `TimeoutError`-on-locate-style) requiring different collected context
and a different LLM prompt — "propose a new selector" vs. "propose a
waiting/retry strategy" are different tasks.

**Resolution — staged scope, not a binary A/B choice:**

```python
from enum import Enum

class FailureType(Enum):
    SELECTOR_NOT_FOUND = "selector_not_found"   # element never existed with this selector
    DETACHED_FROM_DOM = "detached_from_dom"      # existed, framework removed it mid-action
    NOT_VISIBLE = "not_visible"                  # exists in DOM, but not visible (spinner/overlay)
    TIMEOUT_WAITING = "timeout_waiting"           # never reached an actionable state
```

Context Collector routes by failure type from the start:

```python
def collect_failure_context(page, error, original_code, broken_selector=None):
    failure_type = classify_playwright_error(error)
    if failure_type == FailureType.SELECTOR_NOT_FOUND:
        return collect_selector_context(...)   # the semantic-scoring approach above
    elif failure_type == FailureType.DETACHED_FROM_DOM:
        return collect_timing_context(...)      # NOT YET DESIGNED — different data needed
    elif failure_type == FailureType.NOT_VISIBLE:
        return collect_visibility_context(...)  # NOT YET DESIGNED
    # ...
```

**Decision: Sprint 2 implements ONLY `SELECTOR_NOT_FOUND` fully** (the
semantic-scoring pseudo-code already designed above). The `FailureType`
enum and routing function are built now so the architecture doesn't need
reshaping later, but `DETACHED_FROM_DOM` / `NOT_VISIBLE` / `TIMEOUT_WAITING`
branches are explicit `NotImplementedError` placeholders.

**This is a confirmed, MANDATORY future scope expansion, not an optional
nice-to-have** — direct production experience (Salesforce Lightning)
confirms timing/detachment failures are the most common real-world case,
more common than selector renaming. Reasoning for sequencing anyway:
verify the full Sprint 2→3→4 flow works end-to-end on one well-understood
failure type first, then extend to the others with working knowledge of
what the end-to-end pipeline actually needs — rather than designing three
failure-type pipelines simultaneously before any of them have been proven.

Practical consequence: Chaos App will eventually need a 5th mechanism
(or an extension to existing ones) that simulates re-render-mid-action /
detachment — `async_delay` alone doesn't currently simulate "element
existed, then got removed and replaced." This is new scope for the Chaos
App, not just for `phoenix/collector/`.

**Confirmed: deliberately deferred to Sprint 6, not built now.** Decision
reaffirmed in a direct follow-up ("ship one working slice end-to-end,
then expand") rather than building all failure-type mechanisms in
parallel before any of them are proven through the full pipeline.

Concrete spec for Sprint 6, so this isn't just a vague reminder:
- New file: `chaos_app/src/chaos/componentRemount.jsx` — wraps a target
  element; on interaction (or after a short delay), unmounts and
  re-mounts it as a genuinely new DOM node (not just a re-render — the
  old node must actually be replaced, mirroring what Lightning does)
  while keeping it visually identical, so the failure is purely structural
  / timing-based, not visually detectable.
- Also worth closing explicitly in Sprint 6: `asyncDelay.js` already
  produces an invisible→visible transition (via `useChaosDelay`), which
  incidentally covers part of `NOT_VISIBLE` — but this was never named as
  intentional coverage for that failure type. Sprint 6 should make this
  explicit (comment + LEARNINGS note) rather than leaving accidental
  overlap undocumented.
- `TicketList.jsx`'s three structurally-identical rows (`TCK-001/002/003`)
  already provide a ready-made test case for the Sprint 3 `outerHTML`
  collision TODO — no new Chaos App code needed for that specific gap.

### Gap #9 — missing baseline comparison (no-healer / heuristic / LLM)

Raised in follow-up discussion: the Healing Benchmark Runner (Sprint 7/8)
as currently scoped only measures "with healing vs without healing." It
does NOT answer the more important question: **was an LLM actually
necessary?** A simple heuristic (e.g. fuzzy string match / Levenshtein
distance between the old and new selector token, ignoring rotation
suffixes) might solve a large fraction of `selector_not_found` cases with
zero LLM cost or latency. Without this baseline, the project can show
"90% healed" without ever proving the LLM contributed anything beyond
what cheap string matching would have achieved.

This is not a nitpick — it's the difference between "built an LLM-based
self-healer" (sounds like AI-for-AI's-sake) and "measured exactly where
LLM reasoning adds value over heuristics, and where it doesn't" (a real
R&D conclusion, defensible in an interview).

**Resolution:** add a third provider implementing the existing
`BaseProvider` interface — `HeuristicProvider` — using simple fuzzy
matching, no LLM call at all. Because the provider abstraction already
exists (Sprint 0 decision), this costs nothing architecturally: heuristic
matching is just a third provider, not a separate system. Final benchmark
table gains a third column:

| Chaos Level | No Healer | Heuristic Healer | LLM Healer |
|---|---|---|---|
| LOW    | ~72% | ?% | ~98% |
| MEDIUM | ~51% | ?% | ~95% |
| HIGH   | ~29% | ?% | ~90% |

The unknown middle column is the actual experiment. Plausible (and equally
interesting) outcomes: heuristic matches LLM performance on LOW (simple
rotations) but falls off sharply on HIGH (structural DOM changes need real
reasoning) — or heuristic stays surprisingly competitive everywhere, which
would be an honest, valuable conclusion in its own right ("LLM isn't
strictly necessary for healing, but adds explainability heuristics can't").

Status: scoped into Sprint 7/8 (Healing Benchmark Runner), not Sprint 2.
`HeuristicProvider` needs its own file (`phoenix/ai/heuristic_provider.py`)
implementing `analyze_failure()` without ever calling an LLM API.

**Clarification (from follow-up discussion): the heuristic does NOT
depend on historical fingerprinting.** Easy to conflate these — both
involve "matching a selector to something" — but they anchor on different
things entirely:

- **Heuristic (Gap #9, usable now)** anchors on the PRESENT: the broken
  selector's own name (tokenized — same `tokenize_selector()` logic
  already built in Sprint 2, stripping the rotation suffix) compared
  against attributes of elements that exist in the CURRENT live DOM via
  fuzzy/Levenshtein matching. No history required. This is essentially a
  simplified, LLM-free version of what `context_collector.py`'s weighted
  scoring already does — same anchor, no model call at the end.
- **Historical fingerprint (Sprint 6 future consideration, see above)**
  anchors on the PAST: a snapshot of how the element looked the last time
  it was known to work, diffed against the current DOM.

Consequence: the Gap #9 benchmark (No Healer / Heuristic / LLM) is fully
buildable on what already exists from Sprint 0-4 — it does not need to
wait for Sprint 6. Fingerprinting, if pursued later, would be a fourth
column or a modifier on the existing two ("Heuristic + fingerprint", "LLM
+ fingerprint") — an enhancement to the experiment, not a precondition
for running it.

### Project philosophy note: HeuristicProvider is a control, not a product feature

Worth stating explicitly, because it changes how the Gap #9 benchmark
should be talked about and written up, not just how it's built.

`HeuristicProvider` is not "a cheaper alternative healing mode" sitting
alongside Ollama/Anthropic as a third option for users to pick. It exists
as an **experimental control** — the same role a placebo or baseline
plays in any real measurement. Its only job is to answer one question:
how much of the healing problem can be solved WITHOUT an LLM at all?

This reframes what the benchmark is actually for. Most AI-healing
projects report a single number: "the LLM healed 94% of failures." That
number alone says nothing about whether an LLM was the right tool for
the job — it could be 94% because the problem is genuinely hard and
needs real reasoning, or it could be 94% because most of these failures
are trivial string-matching cases that a 20-line regex would have solved
just as well.

With the control in place, the same result becomes: "a simple
tokenization + fuzzy-matching heuristic reached 81% on the same failure
set; the LLM reached 94%. The model's actual contribution was 13
percentage points." That's a fundamentally different — and more
credible — claim. It demonstrates the problem was actually
INVESTIGATED before reaching for an LLM, rather than assuming an LLM was
necessary because the project is about AI.

This is the difference between an "AI everywhere" project and one that
answers a real engineering question: where do deterministic heuristics
stop working, and where does language-model reasoning actually start
being necessary? The second framing is the one worth defending in an
interview — it shows judgment about WHEN to reach for an LLM, not just
the ability to wire one up.

Practical consequence for write-up (Sprint 7/8, README, any future
presentation of this project): always report the heuristic baseline
number ALONGSIDE the LLM number, never the LLM number alone. The gap
between them — not either number in isolation — is the actual finding.

### Gap #10 — missing stop conditions for Autonomous Mode

Raised in follow-up discussion: nothing in the current design prevents
infinite retry loops. Scenario: LLM fix #1 fails → LLM fix #2 fails → LLM
fix #3 fails → ... with no defined endpoint. In Autonomous Mode running
inside CI/CD, this isn't theoretical — it's a direct path to runaway API
cost and runtime, every single pipeline run, with no human in the loop to
notice and intervene.

**Resolution:** stop conditions are a BLOCKING requirement for Sprint 5
(Autonomous Mode), not a later hardening pass. Minimum set:
- `max_attempts` — hard cap on healing retries per failing test (e.g. 3)
- `max_cost_per_test` — token/API spend ceiling per single healing session
- `max_time_per_heal` — wall-clock timeout per healing attempt

Autonomous Mode must not ship — even as a Sprint 5 proof-of-concept —
without these three guards in place. This is unlike most other TODOs in
this file, which describe future refinements; this one describes a
precondition for Sprint 5 being considered "done" at all.

### Gap #5 — no failure classifier component (still open)

`FailureType` enum exists, and the Context Collector pseudo-code references
a `classify_playwright_error()` function — but that function has never
actually been designed. Right now there's a named intention
(`Failure -> Classifier -> Strategy`), not an architecture. Before Sprint 2
code is written, this needs at minimum: a mapping from Playwright exception
types/messages to `FailureType` values, and a decision on whether
classification can be done from the exception alone or needs a DOM probe
(e.g. checking if the element still exists at all vs. exists-but-hidden).
Tracked as a required Sprint 2 sub-task, not a separate future sprint —
the collector can't route by failure type without it.

### Gap #7 — no accounting for cost (tokens, storage, runtime)

Stop conditions (Gap #10, `max_cost_per_test`) touch this, but there's been
no broader reflection on prompt token budgets, DOM snapshot size limits
in storage (not just in the LLM context window), retention policy for
`history_store.py` (Sprint 6) — does old healing history get pruned, ever?
— or wall-clock runtime budget for a full benchmark run across all chaos
levels. Not blocking any current sprint, but should get a dedicated pass
once Sprint 6 (history) and Sprint 7/8 (benchmark) are actually being
built — premature to size these limits before real token/runtime numbers
exist from Sprint 3/4.

### Gap #8 — screenshot under-weighted vs DOM snapshot

`HealingProposal`/`HealingContext` (Sprint 0) already declares
`screenshot_path: Optional[str]`, but every Sprint 2 design discussion
since (semantic scoring, subtree extraction, shadow DOM piercing) has been
entirely DOM-first. The screenshot field exists on paper but has had zero
design attention — no decision on when it's actually useful (e.g. visual
layout bugs a DOM diff can't capture, like an element rendering off-screen
or behind an overlay) vs. when it's dead weight (most `selector_not_found`
cases are arguably fully explainable from DOM alone). Worth a deliberate
decision in Sprint 3 (LLM Analyzer) about whether multimodal input is
actually part of the v1 prompt or explicitly deferred — right now it's
neither decided nor implemented, just declared.

### Verified: Sprint 2 unit tests pass on both dev machines

`tokenize_selector` and `classify_playwright_error` confirmed working via
11 unit tests (8 new + 3 from Sprint 0), green both in the sandbox and on
Marcin's Windows machine. Caught a real bug during test-writing itself:
the rotation-suffix regex was stripping genuine 4-letter words (`form`,
`name`) because it matched on length alone — `.chaos-form` lost "form"
the same way `username-ab12` was meant to lose "ab12". Fixed by requiring
the suffix to mix letters AND digits (true base36 shape) before treating
it as rotation noise — pure-letter 4-char tokens now survive. This is
exactly the kind of bug that looks fine by inspection and only shows up
once a real word collides with the suffix-length heuristic.

### Known inefficiency, not optimized yet: multiple evaluate() calls per failure

`_collect_selector_context` calls `page.evaluate()` up to 4 times per
failure: once for light-DOM scoring, once for shadow-DOM scoring, and once
more per tied top-scoring candidate for landmark lookup. Each round-trip
has real cost (serialization, IPC to the browser process). Sprint 2
prioritized correctness of the scoring logic over this — premature to
optimize before Sprint 3/4 give real numbers on how often ties happen in
practice and how expensive this actually is end-to-end (ties to Gap #7,
cost accounting). Worth collapsing into fewer round-trips once there's
data to justify the refactor, not before.

## Sprint 3 (pre-coding)

### Decision: separate model for Sprint 3 verification, llava parked for later

`defect-pilot`'s `ai/ollama_provider.py` (httpx-based, `/api/generate`,
`stream: False`, `is_available()` health check via `/api/tags`) is the
convention PhoenixQA's `OllamaProvider` follows — confirmed by reading the
actual file rather than guessing the shape.

`defect-pilot` uses `llava` locally (vision-capable, good at analyzing bug
screenshots). PhoenixQA also has `llava:latest` pulled already. But `llava`
is vision-first and built on an older text architecture (Vicuna/Llama2-era)
— reliable structured JSON output is less certain than with newer
text-optimized models.

Decision: pull `llama3.2` specifically for Sprint 3 verification, rather
than debugging prompt/parsing architecture and model JSON-reliability as
one tangled variable. Same instinct as the CHAOS_LEVELS isolation
decision earlier — separate the variables, verify one thing at a time.
`llava` stays installed and gets revisited specifically for Gap #8
(screenshot / multimodal input) once that's actually being decided, not
before. `defect-pilot`'s `complete_with_images()` pattern (raw base64 in
the `images` field, no data URI prefix) is already a usable reference for
that future work.

### Verified: Sprint 3 components built and unit tested (no live Ollama needed yet)

Built `prompt_templates.py` (system + user prompt, SELECTOR_NOT_FOUND
only — see Gap #4), `response_parser.py` (defensive JSON extraction), and
`ollama_provider.py` (httpx-based, mirrors defect-pilot's convention
exactly: `/api/generate`, `stream: False`, `is_available()`-style health
check via `/api/tags`).

Caught a real bug while writing parser tests, same pattern as Sprint 2's
rotation-suffix regex bug: `_extract_json_text`'s bare-object regex
(`\{.*\}`) requires a closing brace, so a TRUNCATED response (model cut
off mid-generation — a realistic failure mode, not a contrived edge case)
never matched the regex at all. This produced a misleading "No JSON
object found" message instead of the more honest "JSON parse error" —
the model clearly tried to respond, it just didn't finish. Fixed by
adding a third fallback: if no complete `{...}` block matches, take
everything from the first `{` onward and let `json.loads()` produce a
real parse error. 10/10 parser unit tests pass; 21/21 total unit tests
pass project-wide.

Not yet tested: an actual live call to `OllamaProvider.analyze_failure()`
against running Ollama + llama3.2. That's the next concrete step — verify
the prompt actually produces usable selector proposals against real
Chaos App DOM context, not just that the parsing plumbing works on
hand-crafted sample strings.

## Sprint 4 — Safe Mode implementation

### Built: full Safe Mode pipeline, wired end-to-end

`BasePage.click()/fill()` now actually call `Healer.attempt_heal()` on a
Playwright timeout (when `healing=True`) instead of raising
`NotImplementedError` — this is the connection point that's been a stub
since Sprint 0. Flow confirmed in direct discussion and matches the
diagram: test fails → `ContextCollector` + LLM analyze → terminal shows
full context (old selector, error, proposal, confidence, reasoning) →
human accepts/rejects → on accept, selector is substituted and the
SAME action is retried in the SAME test step (not a test restart) → on
reject, the ORIGINAL Playwright error propagates so pytest reports the
real failure, not a healing-related one → decision logged either way.

New files: `phoenix/healing/safe_mode.py` (terminal review prompt),
`phoenix/healing/decision_logger.py` (JSON-lines log, NOT SQLite — see
below), `HealingRejectedError` in `healer.py` (lets `BasePage` distinguish
"human declined" from "healing crashed").

### Decision: Healer is lazily constructed in BasePage, not built in __init__

`BasePage.__init__` no longer eagerly creates a `Healer`. Most BasePage
instances in a typical test run never hit a failure path, so constructing
a provider + collector for every single page object would be wasted setup
cost. `_get_healer()` builds it on first actual use instead.

### Decision: ground truth logging — JSON Lines file, not SQLite, for Sprint 4

Confirmed in direct discussion: simple append-only log
(`healing_decisions.log`) now, full `history_store.py` SQLite schema
deferred to Sprint 6 — building the real schema before Gap #1 (healing
correctness definition) is resolved would mean guessing at structure
twice. Each log line captures the FULL decision context (selector, error,
proposal, confidence, reasoning, accept/reject), not just a pass/fail
flag — per direct discussion, the log needs to support a human tracing
back through "what was the diagnosis, was the fix right" after a test run
finishes, not just a binary outcome.

### IMPORTANT — pytest -s required for Safe Mode to work at all

`safe_mode.py` uses Python's `input()` to block and wait for the human's
accept/reject decision. Pytest captures stdout/stdin by default during
test execution — without the `-s` flag (`--capture=no`), the prompt never
reaches the terminal and the test just hangs with no visible explanation.

```bash
pytest tests/chaos/ -m chaos -s
```

This is exactly the kind of gotcha that wastes 20 minutes of confused
debugging on first run if it isn't written down loudly. Documented here
AND needs to land in README's Quickstart section once Sprint 4 testing
is verified end-to-end against real Chaos App + Ollama.

### Verified: 24/24 unit tests pass (3 new for decision_logger)

`decision_logger.py` is the only Sprint 4 piece testable without a live
browser page or a real Ollama call — pure file I/O, tested with pytest's
`tmp_path` fixture. `Healer`/`safe_mode.py` need a real Playwright page
and a real LLM round-trip, so they're exercised via manual end-to-end
testing against Chaos App, not unit tests. No bugs caught this time
(unlike Sprint 2's regex bug and Sprint 3's truncated-JSON bug) — the
logger's logic was simple enough that it passed clean on the first
write, which is itself worth noting as a contrast to the pattern in
earlier sprints.

**Not yet done — next concrete step:** an actual end-to-end run against
the real Chaos App + Ollama + llama3.2, with `pytest -s`, to see the
terminal review prompt fire on a real rotated selector and confirm the
full retry-in-place behavior actually works outside of unit-tested
pieces in isolation.

### First real end-to-end run — caught a bug unit tests couldn't catch

Ran `pytest tests/chaos/ -m chaos -s` against the real Chaos App for the
first time. Two environment setup issues hit first (both Windows/network
specific, not project bugs): `playwright install chromium` failed with
`UNABLE_TO_VERIFY_LEAF_SIGNATURE` (same corporate SSL-inspection pattern
as the earlier `npm install` issue) — resolved with
`$env:NODE_TLS_REJECT_UNAUTHORIZED="0"` for that one install command.

With the browser installed, the real bug surfaced: `classify_playwright_error`
returned `FailureType.UNKNOWN` instead of `SELECTOR_NOT_FOUND`, which sent
execution into the `NotImplementedError` branch reserved for Sprint 6
failure types — even though this WAS a Sprint 2 in-scope case.

Root cause: the classifier required both `"waiting for locator"` AND
`"to be visible"` in the exception message. That pattern matches
Playwright's `click()` timeout wording, but `fill()` — which is what
`ChaosLoginPage.login()` actually calls first — logs only
`"waiting for locator(...)"`, with no `"to be visible"` suffix, because
`fill()` waits for editability, not strict visibility. Every unit test
for the classifier (Sprint 2) had been written against click()-shaped
sample text, so this gap was invisible until a real `fill()` call hit it.

This is the clearest demonstration yet of why "unit tests pass" and "the
pipeline works end-to-end" are different claims — exactly Gap #1's
underlying concern (test passing ≠ correctness), just showing up one
layer earlier than expected, in the classifier rather than in healing
correctness itself.

Fix: loosened the condition to `"waiting for locator" in message` alone —
true for both click() and fill() timeout shapes, still narrow enough to
correctly return `UNKNOWN` for genuinely different message shapes (the
existing "unrecognized timeout shape" test still passes unchanged). Added
a dedicated regression test for the fill()-shaped message specifically,
so this exact gap can't silently reopen. 25/25 unit tests pass after the
fix.

**Practical lesson for future sprints:** classifier/parser logic written
against hand-crafted sample strings is necessary but not sufficient —
real Playwright/Ollama output has shapes we won't think to write samples
for until we see them. Worth running a real end-to-end pass earlier in
each future sprint, not just at the very end, to surface this category of
gap sooner.

### Second real bug from the same end-to-end run: default model mismatch

With the classifier fixed, the request reached `OllamaProvider.analyze_failure()`
and Ollama returned `404 Not Found` on `/api/generate`. Confirmed via a
manual `curl -Method POST` with `"model":"llama3.2"` that the endpoint and
Ollama itself were fine — the 404 was Ollama's response to being asked
for a model that isn't pulled, not a routing/connectivity problem.

Root cause: `Settings.ollama_model` defaulted to `"llama3.1"` (carried
over from before the Sprint 3 model-selection decision), and
`.env.example` still said `OLLAMA_MODEL=llama3.1` too — but `llama3.1` was
never pulled; the actual decision (see "Sprint 3 — Decision: separate
model" above) was `llama3.2`. Anyone whose local `.env` was copied before
that decision silently asks Ollama for a model that doesn't exist on
their machine, and gets a bare 404 with no indication of why.

Fix: corrected the default in both `config/settings.py` and
`.env.example` to `llama3.2`, matching the actual Sprint 3 decision.
Also added a `health_check()` call at the start of `analyze_failure()` —
previously `health_check()` existed but nothing ever called it before
attempting a real request, so this exact failure mode produced a generic
`httpx.HTTPStatusError` instead of the clear, actionable message
`health_check()` was already designed to give ("Run: ollama pull X").

**Practical lesson, reinforcing the one above:** two real bugs found in
one end-to-end run, neither catchable by unit tests, both in the
"plumbing between components" rather than in any single component's
internal logic. This is exactly why Sprint 4 budgeted for a live run
rather than declaring the sprint done on unit tests alone.

### Third iteration: prompt rewrite fixed the actual healing quality problem

Root cause confirmed via temporary diagnostic logging of the full prompt
sent to Ollama (added and removed in `ollama_provider.py` — not meant to
stay in the codebase, just a one-time diagnosis tool). The DOM snapshot
itself was correct and complete — `ContextCollector` was never the
problem. `llama3.2`, given a working snapshot, still either:
(a) echoed the broken selector back as its own "fix" with false high
confidence, or (b) got cut off mid-generation on a verbose `reasoning`
field, producing unparseable truncated JSON.

Original `SYSTEM_PROMPT` described the task at a conceptual level
("propose the most likely replacement") without a mechanical procedure.
Rewrote it as an explicit numbered algorithm: extract the base name from
the broken selector, scan the HTML's attributes, match base names while
expecting a DIFFERENT suffix, copy the actual found value verbatim, and
an explicit rule stating that an identical broken/proposed selector is
itself an error condition. Added one few-shot example showing the exact
input→output shape expected. Also shortened the required `reasoning`
field to "one short sentence" to reduce truncation risk.

Result, confirmed on the next real run: `llama3.2` correctly returned
`username-gffw` and `username-kqt9` — actual rotated values copied
verbatim from the provided HTML — with valid, complete JSON and
reasoning that names the specific attribute found, not a generic
restatement of the task. Both were manually rejected during this run
only to test the reject path, not because the proposals were wrong.

**Sprint 4 conclusion:** the full Safe Mode pipeline — failure →
classify → collect context → LLM analyze → terminal review → log — is
confirmed working end-to-end against a real browser and a real local
LLM. Not yet confirmed: the ACCEPT path (selector substitution + retry
producing an actual green test) — next concrete step before considering
Sprint 4 fully closed.

### Confirmed: ACCEPT path works — username and password healing succeeded twice

Ran the full suite with `y` on every prompt. `username` and `password`
fields healed correctly in BOTH tests — proposed selector substituted,
`fill()` retried, value entered successfully. This is the core Sprint 4
claim confirmed for real: a test action that failed on a rotated selector
can be transparently repaired and continue in the same step.

### Bug found and fixed: empty/zero-confidence proposals must auto-reject, not prompt

One `click()` healing attempt hit a truncated-JSON parse failure (same
known failure mode as before — verbose `reasoning` field, model cut off
mid-generation). `response_parser.py`'s fallback correctly produced
`proposed_selector=""`, `confidence=0.0`. But `Healer.attempt_heal()`
still asked "Accept this fix?" for that empty result. Answering `y` out
of habit (a real, easy-to-make mistake during fast iteration through many
prompts) sent `""` straight into `page.locator("")`, producing a CSS
parse error completely unrelated to the original selector failure —
confusing if you didn't already know why.

Root cause: there was no early-exit check for "this proposal has nothing
in it." A confidence of exactly 0.0 combined with an empty selector is
not a judgment call for a human to weigh — it's the parser's own signal
that nothing usable came back, and asking for "review" of nothing is
itself the bug.

Fix: `Healer.attempt_heal()` now checks `if not proposal.proposed_selector
or proposal.confidence <= 0.0` BEFORE calling `request_human_review()`,
auto-rejecting with a clear message and logging the decision the same as
any other rejection — no silent skip, just no pointless prompt. Added
`tests/unit/test_healer.py` with two tests (mocked provider/collector,
no live page needed): one confirming the empty case auto-rejects without
ever reaching `request_human_review()` (proven by the test completing at
all rather than hanging on `input()`), and one confirming a genuinely
low-but-nonzero-confidence proposal still correctly reaches the human —
the fix only catches the specific empty/zero case, not "low confidence"
in general. 28/28 unit tests pass.

### Scope gap found, not fixed: is_visible()/get_text() never had healing=True at all

`test_invalid_credentials` healed `username`, `password`, AND `btn-login`
successfully (form submission worked), but the test still failed — its
final assertion `is_visible(MSG_ERROR)` returned `False`. `MSG_ERROR` is
a stable selector string in `ChaosLoginPage`, but `is_visible()` and
`get_text()` in `BasePage` never had a `healing` parameter at all —only
`click()` and `fill()` do. The error message element rotates its
data-testid like everything else in Chaos App, so a stable selector
checking for it will fail just as surely as a stable `fill()` selector
would — there was simply never a healing path available for read-only
assertions.

This is a deliberate Sprint 0 scope boundary surfacing for the first
time, not a new bug — `BasePage`'s healing hooks were designed around
"actions that DO something" (click, fill), not "assertions that CHECK
something." Whether read-only assertions should ALSO be healable is a
real open question: arguably yes (a flaky assertion selector is just as
real a maintenance cost as a flaky action selector), but it also raises
a new question Safe Mode hasn't had to answer yet — what does "healing"
even mean for an assertion that returns a boolean rather than performing
an action? Worth deciding deliberately in a future sprint rather than
bolting on `healing=True` to `is_visible()` reactively.

### Verified: infrastructure failures correctly bypass healing entirely

Curiosity-driven experiment (per direct discussion: "z ciekawości sprawdzę
co się stanie jak wyłączę naszą Chaos App, taka symulacja server error"):
ran the test suite with Chaos App's dev server stopped. Result: clean,
fast failure (6.36s) — `Page.goto: net::ERR_CONNECTION_REFUSED`, raised
directly from `login_page.open()` → `navigate()`, with the Healer never
invoked at all.

This confirms the healing=True boundary is in the right place: `navigate()`
never had a healing parameter, because "the server isn't there" and "the
selector changed" are fundamentally different failure classes — no
selector-repair logic, however good, can fix a server that isn't running.
No wasted Ollama round-trip was attempted on a problem an LLM can't solve.
Good evidence the architecture's scope boundaries (healing=True only on
click()/fill(), never on navigate()) hold up under a failure mode that
wasn't explicitly tested for, not just the ones Sprint 2-4 were built
around.

## Sprint 5 (pre-coding) — Autonomous Mode design

Before writing any code, a detailed design discussion resolved five
open questions from Gap #10 and surfaced one genuinely new gap (#11).

### Decision: max_attempts is total-per-session, with per-selector tracking

Considered `max_attempts_per_selector` alone — rejected. A login flow
with 4 fields, each healing independently with its own counter of 3,
could legally execute 4×3=12 healing attempts in a single test run,
which is not what "max 3 attempts" was meant to mean from a budget
perspective. What actually matters business-wise is: how many times do
I let AI intervene in THIS ONE RUN.

Resolved with two-tier tracking:
```python
HealingSession:
    attempts_total       # hard cap across the whole session

HealingAttempt:
    selector
    attempt_number_for_selector   # tracked per-selector too, for diagnostics
```
`max_attempts_total` (e.g. 5) is the actual stop condition. Per-selector
attempt numbers are still recorded — useful diagnostic signal ("this one
selector is unusually problematic") for Sprint 6 history, but not itself
a limit.

### Decision: budget in tokens/time, never in currency

Strong position, fully adopted: never hardcode a dollar cost. Model
pricing changes (cited example: Anthropic's per-token price changing
year over year) — code that encodes "$15/1M tokens" becomes wrong
silently when pricing changes, while "8000 input tokens" is a fact that
never goes stale. The provider's only job is to report neutral facts:
```python
ProviderResult:
    input_tokens
    output_tokens
    elapsed_ms
```
A separate `HealingBudget` (tokens_used, time_used, attempts_used)
consumes these reports and enforces limits. Users who want a dollar
figure can compute it themselves from token counts at whatever the
current price happens to be — that conversion does not belong in this
codebase.

### Decision: max_time_per_heal wraps the full lifecycle, not just the LLM call

CI doesn't care that the LLM responded in 2s if retry logic then took
90s — the number that matters is the full `collect() + analyze() +
apply() + retry()` lifecycle, measured as one wall-clock span. Timing
only the LLM call would under-report the actual cost of a healing
attempt to anyone reading a CI report.

### Decision: three distinct exception types, not one

Originally only `HealingRejectedError` existed (Sprint 4, for human
rejection). Confirmed these are three genuinely different failure
classes, not variations of one:

- `HealingRejectedError` — the LLM responded, but the fix was bad /
  declined (existing, Sprint 4)
- `HealingLimitExceededError` — the system stopped healing because a
  budget (attempts/tokens/time) was exhausted, NEW for Sprint 5
- `HealingFailedError` — the LLM/API call itself raised an exception
  (network error, malformed request, etc.), NEW for Sprint 5

Rationale: a CI report reading "FAILED: limit exceeded" tells a very
different story than "FAILED: bad proposal" or "FAILED: provider
crashed" — collapsing them into one exception type would make failure
reports far less actionable.

### Decision: confidence threshold is a configurable policy, not a hardcoded constant

Rejected hardcoding `confidence >= 0.75` directly in `Healer`. Instead:
```python
AutonomousPolicy:
    min_confidence
    max_attempts
    max_tokens
    max_time
```
This cleanly separates Safe Mode (confidence is informational, the
human decides) from Autonomous Mode (confidence is a hard gate, the
system decides) — both modes share the same underlying
collect→analyze pipeline, differing only in policy.

### Gap #11 (NEW) — confidence ≠ correctness

The single most important point raised in this discussion, and a
genuinely new gap, not a restatement of Gap #1 or #3.

An LLM can report `confidence: 0.99` while pointing at the WRONG
element. The model being confident does not make it correct. Concrete
failure scenario: a `username` field heal picks the wrong input
(perhaps a search box with a similarly-rotated `data-testid`), `fill()`
succeeds at the Playwright level with zero exceptions, but the
subsequent login attempt fails for reasons that look like a completely
unrelated bug 20 actions later. The healing was technically
"successful" and substantively wrong.

### Resolved: where does correctness validation belong? (Option A vs B vs C)

Three options were weighed for where to catch this:

**Option A — pass a `validate_success` callback into `click()`/`fill()`.**
Rejected. This makes `Healer` aware of business logic — "did the login
succeed," "is the basket total correct" — which is a different
responsibility than "recover the ability to perform this action."
Within a year this style of API tends to accumulate
`validate=..., policy=..., hooks=..., telemetry=...` parameters on every
single action call, and `Healer` quietly becomes a second testing
framework living inside a self-healing framework. A clear SRP violation.

**Option B — Healer does its job, business correctness stays entirely
in the test's own assertions** (the status quo, unchanged). Drawback:
when a wrong-but-technically-successful heal happens, the eventual
`AssertionError` can land many steps later, far from the actual
`click()`/`fill()` that was the real problem — a real diagnosis cost.

**Option C — Healer validates only TECHNICAL success criteria,
Playwright-equivalent in spirit**: did the exception clear, did the
retried action execute without raising, does the locator still resolve,
is the page still open. Explicitly NOT business criteria like "was the
right button clicked" or "did the order get saved." Direct analogy:
Playwright's own `click()` never checks "was the order saved" either —
only "did the click happen."

**Decision: Option B, with Option C's technical-criteria framing
applied to whatever IS checked.** Reasoning, stated as a layered
responsibility model:
- Playwright is responsible for performing the action.
- PhoenixQA is responsible for recovering the ABILITY to perform that
  action after a failure.
- The test is responsible for judging whether the application's
  behavior was correct.

This keeps PhoenixQA a self-healing framework, not a framework that
gradually absorbs test-framework responsibilities. If deeper validation
hooks turn out to be genuinely needed once Sprint 6-8 produce real usage
patterns, the right move is a generic, opt-in policy/hook mechanism
(`AutonomousPolicy(validator=...)` or `HealingHooks(after_retry=...)`)
layered onto the whole Autonomous Mode configuration — NOT a parameter
bolted onto every single `click()`/`fill()` call. Easier to add an
extensible mechanism later than to walk back a callback-per-action API
that's already spread through a codebase.

### Sprint 5 scope, finalized

✔ heal (existing pipeline from Sprint 2-4)
✔ retry (existing, from BasePage)
✔ stop conditions (`HealingBudget`, `max_attempts_total`/tokens/time)
✔ confidence gate (`AutonomousPolicy.min_confidence`)
✔ three distinct exception types
✘ business/correctness validation — deliberately NOT in scope; remains
  the test's responsibility, as it already is today

### Implementation: Sprint 5 code written, 41/41 unit tests pass

Built exactly to the design above, with one necessary refactor discovered
along the way: `BaseProvider.analyze_failure()` had to change its return
type from a bare `HealingProposal` to a new `ProviderResult` wrapper
(`proposal` + `input_tokens`/`output_tokens`/`elapsed_ms`) — `HealingBudget`
needs that token/timing metadata to enforce limits, and the proposal alone
never carried it. This touched `OllamaProvider` (now measures the full
HTTP round-trip via `time.monotonic()` and reads Ollama's own
`prompt_eval_count`/`eval_count` fields), the `AnthropicProvider` stub
signature, and every existing test/mock that constructed a bare
`HealingProposal` from a provider. Chose to update everything now rather
than maintain two competing return-type conventions — better to absorb
this while the codebase is still small.

New files: `phoenix/healing/autonomous_policy.py` (`AutonomousPolicy` for
configured limits, `HealingBudget` for running consumption, separated
per the policy/tracking split discussed above; `HealLifecycleTimer` as a
context manager wrapping the full collect+analyze+apply+retry span).
`Healer` gained `_attempt_heal_safe()` / `_attempt_heal_autonomous()` as
two explicit branches sharing the same collect→analyze pipeline, plus the
three new/updated exception types (`HealingLimitExceededError`,
`HealingFailedError`, alongside the existing `HealingRejectedError`).

`AutonomousPolicy` is configurable via `.env` (`AUTONOMOUS_MIN_CONFIDENCE`,
`AUTONOMOUS_MAX_ATTEMPTS_TOTAL`, etc.) so the policy isn't only
constructible from Python — `Healer.__init__` builds a default policy
from `Settings` when none is passed explicitly.

Unit tests (`tests/unit/test_autonomous_policy.py`,
`tests/unit/test_healer.py`) cover: budget consumption and the
total-vs-per-selector distinction, token limits tripping independently
of attempt count, the budget-exceeded check blocking a provider call
before it happens (confirmed via `assert_not_called()`), a provider
exception still consuming budget, and confidence-threshold rejection
with no human prompt involved. All mocked — no live page or LLM call
needed for any of these; that verification is the next step, against
real Chaos App + Ollama, same as Sprint 4's eventual live run uncovered
real bugs unit tests alone couldn't.

### Verified live: Autonomous Mode runs end-to-end with zero terminal prompts

First real run with `HEALING_MODE=autonomous` against Chaos App + Ollama
(llama3.2). Initial confusion: the run still showed Safe Mode's terminal
prompts and `"mode": "safe"` in the decision log — turned out `.env`
still had `HEALING_MODE=safe`, an easy miss since `.env.example` had
been updated earlier but `.env` itself is gitignored and never
auto-updated by any file swap. Same category of gotcha as the earlier
`OLLAMA_MODEL` default mismatch — worth remembering as a pattern: when
something "should have changed" but didn't, check `.env` itself before
suspecting the code.

With `.env` corrected, the real run confirmed the full design:
- **Zero terminal prompts** for the entire run — confirms
  `_attempt_heal_autonomous()` actually executes, not just the mocked
  unit-test path.
- **High-confidence proposals (0.85-0.95) auto-accepted**: `username`,
  `password`, and `btn-login` all healed and retried successfully with
  no human involved, in a separate run.
- **Zero-confidence proposal auto-rejected, no hang**: a `password` heal
  hit the same known truncated-JSON failure mode as Sprint 4 (verbose
  `reasoning` field, model cut off mid-generation). Parser correctly
  returned `confidence=0.0`; `Healer` correctly rejected it against the
  `0.75` policy threshold with a clear message — `"Autonomous policy
  rejected proposed fix '' ... confidence 0.00 below policy threshold
  0.75"` — and the run continued, never blocking on `input()`.
- **`is_visible(MSG_WELCOME)` assertion still fails** — same known,
  already-documented scope boundary (`is_visible()`/`get_text()` have no
  `healing` parameter), not a new bug. Confirms this boundary holds the
  same way under Autonomous Mode as it did under Safe Mode in Sprint 4.

Sprint 5 is now verified both in isolation (41 unit tests) and live
end-to-end — the core claim ("Autonomous Mode makes its own
accept/reject decision with no human involved, respecting a confidence
policy") is demonstrated working, not just designed.

### Bug found by careful log reading: "mode" field always said "safe", even for Autonomous Mode

Spotted by directly inspecting `healing_decisions.log` after the live
Autonomous Mode run above — every entry said `"mode": "safe"`, including
ones confirmed (via the absence of any terminal prompt) to have gone
through `_attempt_heal_autonomous()`. Root cause: `log_decision()` had
hardcoded `"mode": "safe"` since Sprint 4, with a comment saying "Sprint
5 will log autonomous from the other path" — but when Sprint 5's
`_attempt_heal_autonomous()` was written, its `log_decision()` call never
actually passed a mode override, so the hardcoded value silently won
every time, from both code paths.

This is the same category of bug as the rotation-suffix regex (Sprint 2)
and the truncated-JSON classifier gap (Sprint 4) — looks completely fine
by inspection (the log writes, the JSON is well-formed, every other field
is correct), and only surfaces by actually reading the output critically
rather than just confirming "no exception was raised." Worth naming as a
recurring pattern: a field that's silently wrong is more dangerous than
a missing field, because nothing fails loudly to reveal it.

Consequence if left unfixed: any future Safe-vs-Autonomous comparison
(Sprint 6/7 Healing History, Sprint 8 benchmark) built on this field
would have been silently corrupted — every Autonomous Mode decision
miscounted as Safe Mode.

Fix: `log_decision()` now takes an explicit `mode` parameter (defaulting
to `"safe"` for backward compatibility with existing call sites that
genuinely are Safe Mode), and `Healer` passes `mode="safe"` /
`mode="autonomous"` explicitly from each of its two branches. Two new
unit tests protect this: one confirming `mode="autonomous"` is correctly
recorded, one confirming the default still produces `"safe"` when not
specified. 43/43 unit tests pass.

### Verified: mode fix confirmed live, all 5 entries correctly labeled

Re-ran the same Autonomous Mode scenario after the fix. All 5 log
entries now correctly show `"mode": "autonomous"`, including the
zero-confidence auto-rejection case — confirming the fix works in the
real code path, not just in mocked unit tests.

### Future consideration: richer decision log fields (most already exist in memory, just not wired to the log yet)

Raised in follow-up discussion: `healing_decisions.log` could carry more
diagnostic fields per entry — `provider`, `decision` (richer than a bare
`accepted: bool`), `elapsed_ms`, `input_tokens`, `output_tokens`,
`attempt`. Worth splitting into two buckets, since they have very
different cost/risk:

**Small, safe to add anytime — pure wiring, no new logic:**
- `provider` — `self.settings.ai_provider` is already available in
  `Healer`, just never passed to `log_decision()`.
- `elapsed_ms` / `input_tokens` / `output_tokens` — already captured in
  `ProviderResult` (Sprint 5) and consumed by `HealingBudget`; currently
  thrown away after budget tracking instead of also being logged.
- `attempt` — `HealingBudget.attempts_for(selector)` already computes
  this; just needs to be read and included.

These four are genuinely just "stop discarding data we already have,"
not new design work — safe to add in a small pass whenever convenient,
no architectural decision required.

**Larger, deliberately deferred — needs real design work first:**
- `decision` as a richer enum (e.g. `AUTO_APPLIED` / `AUTO_REJECTED` /
  `HUMAN_APPROVED` / `HUMAN_REJECTED`) instead of a bare `accepted: bool`.
  Today, `accepted: false` doesn't distinguish "zero confidence, nothing
  to evaluate" from "human said no" from "autonomous policy threshold
  not met" — those are three different stories currently flattened into
  one boolean. Worth designing this vocabulary once, deliberately,
  alongside Sprint 6/7's `history_store.py` schema (which already needs
  to resolve Gap #1, healing correctness) — rather than picking enum
  values now and re-doing it when the real schema gets designed.

### Future consideration: Allure Healing Dashboard instead of accumulated screenshots

Raised in follow-up discussion, directly replacing the "Demo" section's
original plan (a handful of terminal screenshots). One dashboard with
several widgets tells a much stronger story than a pile of individual
screenshots — same underlying argument as Gap #9's heuristic control:
a single well-designed comparison communicates more than scattered
point-in-time evidence.

Proposed widgets: success rate, healing timeline, confidence
distribution, top repaired selectors, failure reasons, budget usage,
provider comparison (No Healer / Heuristic / LLM — directly visualizing
the Gap #9 benchmark result).

Important dependency noted: "budget usage" and "provider comparison"
widgets directly require the richer log fields above (`elapsed_ms`,
tokens, `provider`) — these two future-ideas aren't independent, the
dashboard is the consumer of the enriched log. Sequencing: enrich the
log first (small fields now or in Sprint 6), build `history_store.py`
(Sprint 6/7) and the benchmark runner (Sprint 8), THEN the Allure
dashboard (Sprint 9) has real data to render instead of placeholder
numbers.

### Implemented now (not deferred): the "small bucket" log fields

Per direct discussion, decided to do the small/safe bucket immediately
rather than wait for Sprint 6 — `provider`, `elapsed_ms`, `input_tokens`,
`output_tokens`, `attempt` added to `log_decision()` as optional
parameters (defaulting to `None` so older call sites without this data
still log valid entries). `decision` enum confirmed deferred per direct
agreement ("decision może poczekać").

One real bug caught while wiring this through: existing `test_healer.py`
mocks used `MagicMock()` for `settings` without setting `ai_provider` to
a real value — once `Healer` started reading `self.settings.ai_provider`
to log it, `json.dumps()` choked on trying to serialize a `MagicMock`
object. Same lesson as Sprint 2/4's other "looks fine until you actually
exercise the new code path" bugs — fixed by setting `settings.ai_provider
= "ollama"` explicitly in the test helper. Also added a dedicated test
(`test_log_entry_includes_provider_tokens_and_attempt_number`) that reads
back the actual log file content rather than just confirming "no
exception was raised" — verifying a logging fix by checking the log
itself, not by absence of a crash. 44/44 unit tests pass.

Note: in Autonomous Mode, `elapsed_ms` logs the FULL collect+analyze
lifecycle via `HealLifecycleTimer` (matching what `max_time_per_heal_ms`
actually measures), not just the LLM call's own `ProviderResult.elapsed_ms`
— the two numbers differ and the log intentionally keeps the one that
matches the budget check it sits next to.

## Process reflection (not a sprint change)

A morning-after observation worth recording verbatim in spirit, because
it's a genuinely useful meta-comment on how this project has actually
been built, not a technical decision:

PhoenixQA's SDLC has been inverted relative to a classical V-model. The
project started from a single, narrow requirement ("the self-healer will
heal locators") and every subsequent requirement — failure type
classification, confidence policy, stop conditions, the heuristic
control, business-validation boundaries — was DISCOVERED through
building, not specified up front. Genuinely Agile/incremental in
practice, but also genuinely backwards from "requirements → design →
build → test" as a textbook would draw it. 13+ years of QA instinct
correctly flags this as unusual — and also correctly recognizes it as
how real incremental product development actually happens, as opposed
to the V-model fiction.

**Concrete consequence for Sprint 8 (Healing Benchmark Runner):** because
the whole project's STLC has been informal and emergent so far (manual
end-to-end runs catching real bugs, ad-hoc but rigorous), Sprint 8 is the
moment to do a PROPER STLC pass — not just write a benchmark runner as
more code, but treat the benchmark itself as something requiring genuine
test planning: a clear test strategy (what is actually being measured
and why), defined entry/exit criteria (when is a benchmark run
considered complete and trustworthy), and — critically — validation of
the benchmark's own measurement validity before trusting its output.

Why this matters specifically for Sprint 8: the entire Gap #9 narrative
("we measured whether the LLM was actually necessary, rather than
assuming it") only holds up if the measurement itself was done properly.
An informally-built benchmark producing a number nobody rigorously
validated would undercut the exact R&D credibility the heuristic control
was designed to provide. Not a scope change — a reminder to apply real
STLC discipline specifically at the one sprint where the project's
output is itself a measurement instrument, not a feature.

---

## Sprint 6 (pre-coding) — Failure type expansion: four architectural decisions before writing code

### Why this round of gap analysis matters more than the previous ones

Every prior sprint's gap analysis (Gap #4 in Sprint 2, Gap #10/#11 in
Sprint 5) was found by trying to write pseudo-code and noticing it didn't
fit. This time the gaps were found BEFORE any pseudo-code — a direct,
critical review of the Sprint 6 plan surfaced four decisions that each
reshape a core abstraction (`ContextCollector`, `HealingProposal`, the
prompt layer) before a single `DetachedFromDomCollector` line gets
written. Confirmed instinct from Sprint 2: "better to prove the full
pipeline on one well-understood failure type first" — but the corollary,
now that a SECOND failure type is actually being built, is that the
abstractions designed around ONE failure type (`SELECTOR_NOT_FOUND`) need
to be checked for whether they generalize, not assumed to.

Agreement reached in direct discussion: not only should this gap analysis
happen before code, it should go FURTHER than previous sprints' analyses —
Sprint 5 already showed that "the bigger the scope taken at once, the
higher the chance of an architectural gap surfacing mid-sprint." Sprint 6
responds by both resolving four decisions up front AND splitting
implementation into sub-sprints (see below) rather than one continuous
Sprint 6 push.

### Decision #1 (→ Gap #12, NEW) — "recover selector" vs "recover action"

For `SELECTOR_NOT_FOUND` the framing was always clean: selector stops
resolving → LLM proposes a new selector → done. `DETACHED_FROM_DOM` breaks
this framing at the root, not at the edges:

```
selector resolves fine
        │
element exists
        │
framework re-renders mid-action
        │
old element node is gone, a new (structurally identical) one exists
```

There is no "broken selector" to replace here — the selector may well
still be correct. What actually failed is the ACTION (the click/fill
against a specific element reference), not the LOCATOR STRING. Playwright
already retries a locator against the live DOM by default; what it does
NOT do is retry an in-flight action after the target it had committed to
disappeared mid-click. This means `Healer` for `DETACHED_FROM_DOM` isn't
proposing a replacement selector — it's proposing a RECOVERY STRATEGY for
an interrupted action (re-locate + retry, wait-and-retry, etc.).

**Decision:** `DETACHED_FROM_DOM` (and, by the same reasoning, `NOT_VISIBLE`
and `TIMEOUT_WAITING`) are not "selector healing" — they're "action
recovery." `SELECTOR_NOT_FOUND` is the special case where recovery happens
to mean "propose a new selector." This is now the intended reading of
Gap #4's original framing ("selector healer" vs "UI automation healer"
are the same higher-level problem) — Sprint 6 is where that framing has
to actually be load-bearing in the code, not just in prose. Filed as
**Gap #12** in `docs/gaps.md` since it's a genuinely new architectural
question, not a restatement of Gap #4 (Gap #4 was "should we build this
at all"; Gap #12 is "what does the abstraction look like now that we are").

### Decision #2 — ContextCollector becomes polymorphic, not an if/elif ladder

Current `ContextCollector.collect()` (Sprint 2) routes on `failure_type`
with a single `if failure_type == SELECTOR_NOT_FOUND: ... else: raise
NotImplementedError`. Extending this with three more branches, each
needing DIFFERENT collected data (DOM subtree for selector matching vs.
timing/mutation-observer data for detachment vs. computed-style/overlay
data for visibility), is exactly the kind of branching that starts to
smell once a third and fourth branch join a second — enough real
divergence in what each branch actually DOES that a shared function body
stops being a convenience and starts being a liability.

**Decision:** introduce a `BaseContextCollector` (ABC) with one
`collect(broken_selector, error, original_code) -> HealingContext`
method, and one concrete subclass per `FailureType`:

```
phoenix/collector/
├── context_collector.py       # becomes a thin router/factory, mirrors
│                               # provider_factory.py's existing pattern
└── collectors/
    ├── selector_collector.py      # today's _collect_selector_context, moved as-is
    ├── detached_collector.py      # NEW, Sprint 6B
    ├── visibility_collector.py    # NEW, future sprint
    └── timeout_collector.py       # NEW, future sprint
```

`ContextCollector.collect()` keeps its role as the single entry point
`Healer` calls, classifies via `classify_playwright_error()` same as
today, then delegates to the matching subclass instance. No behavior
change for `SELECTOR_NOT_FOUND` — this is a pure refactor for that path,
with the payoff showing up in Sprint 6B onward.

### Decision #3 — the prompt layer splits the same way

`prompt_templates.py`'s `SYSTEM_PROMPT` is written entirely around "find
a replacement selector in this HTML." For `DETACHED_FROM_DOM` the task
given to the model is categorically different — not "find X in this
snapshot" but "given this sequence of DOM mutation events / timing data,
should the action be retried, and after what wait?" These are different
COGNITIVE tasks for the model, not just different template strings —
conflating them into one big prompt with conditional sections would
produce a worse prompt for both cases than two focused ones.

**Decision:** mirror Decision #2's structure in the prompt layer:

```
phoenix/ai/prompts/
├── selector_prompt.py     # today's SYSTEM_PROMPT + build_user_prompt, moved as-is
├── detached_prompt.py     # NEW, Sprint 6C
├── visibility_prompt.py   # NEW, future sprint
└── timeout_prompt.py      # NEW, future sprint
```

`prompt_templates.py` keeps a small `get_prompt_for(failure_type)` router
function so `OllamaProvider`/`AnthropicProvider` don't need to know which
prompt module to import directly.

### Decision #4 — `HealingProposal` cannot stay the universal return type

This is the decision with the widest blast radius, so it's flagged loudly
rather than folded in quietly. `HealingProposal` today is:

```python
proposed_selector: str
confidence: float
reasoning: str
alternative_selectors: list
```

This shape is meaningless for `DETACHED_FROM_DOM` — there is no
"proposed_selector" to give if the actual proposal is "wait 400ms and
retry the click." Forcing every future failure type's output through
`proposed_selector` would mean either (a) abusing that field to carry
non-selector data as a string, which corrupts its meaning for every piece
of downstream code that reads it (decision logger, Safe Mode terminal
display, Autonomous Mode's confidence gate), or (b) bolting on
`wait_ms: Optional[int] = None`, `retry: Optional[bool] = None`, etc. as
more and more optional fields on one dataclass — the same anti-pattern
already rejected once, for a different reason, in Gap #11's "Option A"
(a callback-per-action API accumulating parameters over time).

**Decision:** introduce a small `HealingAction` type hierarchy, with
`HealingProposal` becoming (in effect) the `SELECTOR_NOT_FOUND`-specific
member of that hierarchy rather than the universal type:

```python
class HealingAction(ABC):
    confidence: float
    reasoning: str

@dataclass
class SelectorReplacement(HealingAction):
    proposed_selector: str
    alternative_selectors: list = field(default_factory=list)

@dataclass
class RetryStrategy(HealingAction):        # DETACHED_FROM_DOM
    wait_ms: int
    reacquire_locator: bool

@dataclass
class WaitStrategy(HealingAction):         # TIMEOUT_WAITING
    wait_ms: int

@dataclass
class VisibilityStrategy(HealingAction):   # NOT_VISIBLE
    action: str   # e.g. "scroll_into_view", "dismiss_overlay", "wait"
```

**Sprint 6 scope:** declare the hierarchy now (same move as the
`FailureType` enum in Sprint 2 — declare the shape so nothing needs
reshaping later, implement only what's needed this sprint). Only
`SelectorReplacement` and `RetryStrategy` get real provider
implementations in Sprint 6; `WaitStrategy`/`VisibilityStrategy` stay
declared-not-implemented until their own sprints, exactly like
`FailureType`'s unimplemented branches did in Sprint 2.

**Required refactor, not optional:** `ProviderResult.proposal` becomes
`ProviderResult.action: HealingAction`, and every call site that reads
`proposal.proposed_selector` / `proposal.confidence` directly (`Healer`,
`safe_mode.py`'s terminal display, `decision_logger.py`) needs updating
to branch on the concrete `HealingAction` subtype, or to rely on fields
common to the base class (`confidence`, `reasoning`) where it can stay
type-agnostic. `response_parser.py`'s fallback (`_fallback_proposal`)
also needs an equivalent per-action-type fallback path. Tracked as a
blocking Sprint 6 sub-task, not a "nice to have" — same seriousness as
Sprint 5's `HealingProposal → ProviderResult` refactor, which touched the
same breadth of call sites.

### Decision: Sprint 6 is broken into sub-sprints, DETACHED_FROM_DOM only

Same instinct as Sprint 2's "prove one failure type end-to-end before
generalizing," applied one level deeper this time — even within ONE new
failure type, the pipeline gets built and verified in thin vertical
slices rather than all four layers (classifier → collector → prompt →
strategy) at once:

| Sub-sprint | Scope | Exit criterion |
|---|---|---|
| 6A | `chaos_app/src/chaos/componentRemount.jsx` (per existing spec) + classifier extended to recognize `DETACHED_FROM_DOM` | Classifier correctly returns `DETACHED_FROM_DOM` on a real remount-mid-action failure — verified live. **Zero healing logic touched.** |
| 6B | `DetachedFromDomCollector` (Decision #2) | Collector gathers real timing/mutation context from a live page — verified against real Chaos App, not yet fed to an LLM |
| 6C | `detached_prompt.py` (Decision #3) | Prompt produces a parseable `RetryStrategy`-shaped response against real Ollama output |
| 6D | `Healer._attempt_heal_*` branches handle `RetryStrategy` end-to-end | Full collect→analyze→apply→retry loop confirmed live for `DETACHED_FROM_DOM`, both Safe and Autonomous Mode |

`NOT_VISIBLE` and `TIMEOUT_WAITING` are explicitly NOT started until
6A-6D are done and verified — same sequencing logic as Sprint 2→3→4→5,
and the same reason: each vertical slice has historically surfaced a real
bug (Sprint 4's `fill()` vs `click()` classifier gap, Sprint 5's
mode-logging bug) that would have been masked by building breadth-first.

### Reaffirmed philosophy: divergence over unification

Explicit, deliberate stance for Sprint 6 and beyond, confirmed in direct
discussion: PhoenixQA does NOT try to collapse `selector_not_found` /
`detached_from_dom` / `not_visible` / `timeout_waiting` into one generic
"AI fixes it" mechanism. The README already stated this ("more than one
root cause") as a framing choice; Sprint 6 is where it becomes an
architectural commitment — `BaseContextCollector` subclasses, per-type
prompts, and a `HealingAction` hierarchy are MORE code than a single
unified path would be, and that's treated as a sign of a correctly-shaped
architecture for this problem, not as premature complexity. The
alternative — one `ContextCollector`, one prompt, one `HealingProposal`
shape stretched to cover four unrelated failure modes — would look
simpler on a diagram and be actively wrong the moment failure type #3
needed data #1 and #2 never needed. If, after Sprint 6, the codebase has
more specialized components than shared logic, that is read as a sign of
a well-fitted architecture, not over-engineering.

---

## Sprint 6A — component remount mechanism + classifier extension (implemented, pending live verification)

**Retrofit note:** this sprint's entries were written chronologically as
the work happened, mixing decision/implementation/verification/
conclusion/follow-up in the order conversations actually occurred — the
sprint ran long enough (four escalating experiments, two unrelated bugs
found along the way) that this is now the first entry worth applying a
stricter structural convention to, going forward. Subsection headers
below are tagged with `[Decision]` / `[Implementation]` / `[Verification]`
/ `[Conclusion]` / `[Follow-up]` as a light retrofit — signposting only,
no prose rewritten — so the phase of each entry is scannable without
reading it top to bottom. This tagging convention applies to **new**
sprint entries from here on; the rest of this file's history is
deliberately left as originally written (see this file's intro: the
chronological journal shows the actual thinking process, not a cleaned-up
version of it).

### [Decision] Design refinement from direct discussion: remount CAUSE, not just remount EXISTENCE

Before writing `componentRemount.jsx`, the initial one-size-fits-all "chaos
timer" idea was refined into something more useful scientifically. Real
component remounts have distinct real-world causes, and a healer's
behavior might plausibly need to differ depending on which one occurred:

- **TIMEOUT** — a periodic re-render unrelated to user interaction (e.g.
  a polling subscription re-rendering its container).
- **STATE_CHANGE** — typing → validation → re-render. Very common in
  form-heavy enterprise UIs.
- **NETWORK_RESPONSE** — click → `fetch()` → response → component
  recreated. Judged the second-most-common real enterprise case after
  TIMEOUT, based on direct experience.

This turns Chaos App from testing "does DETACHED_FROM_DOM handling exist
at all" into eventually testing "does the Healer's behavior correctly
depend on WHY the detachment happened" — a more interesting scientific
question, one level beyond what Sprint 6A itself answers.

**Decision: implement ONLY `RemountTrigger.TIMEOUT` in Sprint 6A.** Same
phased-rollout instinct as `FailureType` in Sprint 2 and `CHAOS_LEVELS`
in Sprint 1 — declare the full enum now (`TIMEOUT`, `STATE_CHANGE`,
`NETWORK_RESPONSE`) so `componentRemount.jsx` doesn't need reshaping when
the other two get built, but implement one variant fully rather than
three shallowly. `STATE_CHANGE` is tentatively slotted for Sprint 8/9,
`NETWORK_RESPONSE` for Sprint 10 — not committed dates, just a plausible
sequencing noted for future reference. Requesting an unimplemented
trigger throws immediately and loudly (mirrors the Python-side
`NotImplementedError` convention already used in `context_collector.py`
and `failure_classifier.py`) rather than silently no-op'ing.

### [Decision] Design refinement: remount ONE component, not the whole form

A second refinement from the same discussion: remounting an entire
`<form>` would be a much cruder simulation than what real frameworks
actually do. React reconciliation and Lightning re-renders typically
replace one component at a time, leaving siblings untouched — a
`<button>` gets recreated while the inputs around it are undisturbed, not
"the whole screen goes away and comes back."

**Decision:** `ComponentRemountWrapper` wraps exactly one child element.
Implementation forces a genuine DOM node replacement (not just a
re-render) by changing the wrapped child's `key` prop on a timer — React
treats a key change as "this is a different element" and tears down the
old DOM node rather than patching it in place. This distinction matters:
a same-node re-render would never actually produce a
`DETACHED_FROM_DOM`-shaped Playwright failure, since Playwright would
just see the same node with possibly-updated attributes.

**Decision: repeats on an interval (200-800ms), not a single one-shot
remount.** A single remount only rarely collides with an in-flight
Playwright action. A repeating remount both matches real re-render loops
(which recur, not fire once) and meaningfully increases the odds that a
live test run actually reproduces the target failure within a normal
test timeout window.

### [Decision] Target the login submit button, continuing the same research story

Consistent with the project's established pattern of changing one
variable at a time (Sprint 2's "prove SELECTOR_NOT_FOUND fully before
generalizing," Sprint 6's "prove DETACHED_FROM_DOM fully before
NOT_VISIBLE/TIMEOUT_WAITING"): the first `DETACHED_FROM_DOM` target is
`LoginForm`'s submit button, not a new component or a different form.
Sprint 2 through 5 were all built and verified against the same login
flow — introducing a new failure type AND a new UI scenario
simultaneously would confound which variable caused what, if something
doesn't work as expected on the first live run. Login is also the
simplest possible case to reason about (`fill → fill → click → element
detached`) and the natural first row in the eventual Sprint 8 benchmark
table, for the same reason `selector_not_found` used login first.

**Consequence:** `component_remount` joins `shadow_dom` as an
INDEPENDENT flag (`COMPONENT_REMOUNT_ENABLED` / `VITE_COMPONENT_REMOUNT_
ENABLED`), not a member of `CHAOS_LEVELS`. Same reasoning as Sprint 1's
Shadow DOM decoupling: this isn't "more chaos" on the
selector-rename/DOM-mutation/timing axis the levels already cover — it's
a different failure family entirely, combinable with any level (e.g.
`HIGH + component_remount_enabled` is a valid, meaningful combination
once Sprint 7's benchmark runner exists to actually run it).

### [Implementation] Classifier extended, ContextCollector untouched (as scoped)

`classify_playwright_error()` gained a new check for
`DETACHED_FROM_DOM`, based on substring matches against Playwright's
documented actionability-check vocabulary (`"not attached to the dom"`,
`"element is not attached"`, `"was detached from the dom"`). Checked
**before** the existing `"waiting for locator"` check, because a
detached-mid-action message also contains that phrase (Playwright logs
it for every action) — the more specific "not attached" signal has to
win, or every `DETACHED_FROM_DOM` failure would silently misclassify as
`SELECTOR_NOT_FOUND`.

`ContextCollector.collect()` is UNCHANGED apart from a clarified
`NotImplementedError` message pointing at Sprint 6B specifically — per
the Sprint 6A exit criterion, zero collection or healing logic was
touched this sub-sprint. A `DETACHED_FROM_DOM` failure today still
raises `NotImplementedError` after being correctly classified; that's
the intended state until Sprint 6B ships `DetachedFromDomCollector`.

**Honest epistemic flag, consistent with how this file has always
handled classifier changes:** the substrings above are inferred from
Playwright's public actionability-check documentation, not yet captured
from a real Playwright error produced by `componentRemount.jsx` running
against a live browser. Sprint 2's original classifier and Sprint 4's
`fill()`/`click()` fix both needed correction after a real end-to-end run
revealed a message shape hand-crafted samples didn't anticipate — there
is no reason to expect this branch is exempt from that same pattern.
Four new unit tests (`TestClassifyPlaywrightErrorDetachedFromDom`) cover
the hand-crafted samples, including the critical ordering case (detached
message that also contains "waiting for locator" must still classify as
`DETACHED_FROM_DOM`), but these are NOT a substitute for a live run —
same distinction this project has drawn since Sprint 2's "unit tests
pass" vs. "pipeline works end-to-end."

**Sprint 6A exit criterion status: implemented, live verification
pending.** The classifier-only exit criterion from the Sprint 6 sub-sprint
table ("classifier correctly returns DETACHED_FROM_DOM on a real
remount-mid-action failure — verified live") requires an actual
`pytest tests/chaos/ -m chaos -s` run against Chaos App with
`COMPONENT_REMOUNT_ENABLED=true` / `VITE_COMPONENT_REMOUNT_ENABLED=true`
on both sides. Not yet run as of this entry. Next concrete step before
Sprint 6A is considered closed — same discipline as every prior sprint's
"built and unit tested" vs. "verified live" distinction.

### [Verification] Bug found during first live test run after Sprint 6A changes: BasePage never actually caught Healer's decline exceptions

First `python -m pytest tests/chaos/ -m chaos -s` run after copying the
Sprint 6A files in produced a confusing failure — NOT related to
`componentRemount.jsx` at all (that mechanism wasn't even enabled yet;
`COMPONENT_REMOUNT_ENABLED` defaults to `false` and the run used
defaults). `failure_type: "selector_not_found"` in `healing_decisions.log`
confirmed this: `username` and `password` healed and were accepted
normally (autonomous mode), but `btn-login` hit the same already-known
Ollama truncated-JSON failure mode documented repeatedly since Sprint 4
(verbose `reasoning` field, model cut off mid-generation) — nothing new
about the LLM behavior itself.

What WAS new: the test failed with

```
phoenix.healing.healer.HealingRejectedError: Autonomous policy rejected
proposed fix '' for broken selector '[data-testid='btn-login']':
confidence 0.00 below policy threshold 0.75
```

— not the underlying `playwright._impl._errors.TimeoutError` that
actually triggered healing in the first place. This directly contradicts
what `healer.py`'s own docstrings have said since Sprint 4/5:
`HealingRejectedError`'s docstring states "the ORIGINAL test failure is
what should actually be reported... let the original Playwright error
surface to pytest rather than this one," and the `Healer` class docstring
says the same for all three exception types. Checked `pages/base_page.py`
directly: `click()`/`fill()` catch `PlaywrightTimeout` and call
`attempt_heal()`, but never wrapped that call in a `try/except` for
`HealingRejectedError` / `HealingLimitExceededError` / `HealingFailedError`
— so whichever of those three the Healer raised propagated straight to
pytest instead of the original timeout. Documented design intent and
actual implementation had quietly diverged since Sprint 4, and nothing
had exercised this exact path clearly enough to surface it — in Safe
Mode a human typically accepts good proposals, and prior Autonomous Mode
live runs (Sprint 5) apparently didn't examine the pytest-level failure
message closely enough to notice the mismatch, only the decision log.

This is the same category of bug as the Sprint 2 rotation-suffix regex
and the Sprint 5 hardcoded log mode: looks completely fine by
inspection (the code runs, an exception IS raised, the test DOES fail as
a failing heal should), and only surfaces by checking that the RIGHT
exception is what's actually surfacing — "a test fails" and "a test
fails with an actionable, correct message" are different claims, exactly
Gap #1's underlying "test passing ≠ correctness" concern showing up in
error reporting rather than in healing correctness this time.

**Fix:** `BasePage.click()`/`fill()` now wrap `attempt_heal()` in a
`try/except` for the three decline exceptions and re-raise the ORIGINAL
Playwright exception (`e`) — matching the documented contract exactly.
The full "why healing failed" detail (confidence, raw LLM response,
reasoning) remains available in `healing_decisions.log` for anyone who
needs to diagnose it; pytest's own failure report goes back to being the
same clean, familiar `TimeoutError` a reader would expect whether or not
healing was even enabled. Six new unit tests
(`tests/unit/test_base_page.py`) cover all three decline exception types
for both `click()` and `fill()`, plus regression coverage for the
successful-heal and healing-disabled paths, using a mocked `Healer` (no
live page or LLM needed — same testing posture as `test_healer.py`).
25/25 unit tests pass.

**Note for the still-pending Sprint 6A live verification:** this fix is
orthogonal to whether the `DETACHED_FROM_DOM` classifier substrings are
correct — that question is still open and needs a run with
`COMPONENT_REMOUNT_ENABLED=true` (root `.env`) AND
`VITE_COMPONENT_REMOUNT_ENABLED=true` (`chaos_app/.env`, chaos app dev
server restarted after the change) on both sides. Today's run, by
coincidence, surfaced a real but unrelated bug before Sprint 6A's actual
mechanism was ever exercised — worth remembering as a reminder that a
red test run can be carrying more than one finding at once, and each one
deserves its own diagnosis rather than being attributed to whatever
change was most recent.

### [Verification] Recurring pattern confirmed: `chaos_app/.env` didn't pick up the new flag either

Same live-verification session, same underlying cause as the root `.env`
gotcha above, just on the Chaos App side this time: `VITE_COMPONENT_
REMOUNT_ENABLED` was added to `chaos_app/.env.example` but never
propagated to the real, gitignored `chaos_app/.env` — the debug panel
correctly showed `Component Remount ... disabled` even after a full
`npm run dev` restart, because the env var genuinely wasn't set to
anything, not because Vite failed to pick up a change. Confirms the
Sprint 5 lesson generalizes beyond the Python side: `.env.example`
changes never reach either real `.env` file automatically, on either
side of this repo, and checking the actual gitignored file directly is
always the first move before suspecting the code — this is now the
second time this exact category of gotcha has appeared (Sprint 5:
`OLLAMA_MODEL`/`HEALING_MODE`; Sprint 6A: `VITE_COMPONENT_REMOUNT_ENABLED`).

### [Verification] BasePage correctly re-raises the original Playwright error, confirmed live

The fix documented above was confirmed against a real run: pytest's
`short test summary info` reported `playwright._impl._errors.TimeoutError`
for both failing tests, not `HealingRejectedError` — exactly the intended
behavior. Traceback confirmed the new `except`/`raise e` path was the one
actually taken (`pages\base_page.py:99: in fill / raise e`). This closes
the loop on that fix — implemented, unit tested, and now also confirmed
live, same three-stage verification bar every other fix in this project
has needed.

### [Decision] Mechanism override, replacing a rejected "NONE" level

Attempting to actually reproduce `DETACHED_FROM_DOM` live surfaced a
real, structural problem, not just a timing-luck problem: `ChaosLoginPage`'s
`BTN_SUBMIT` selector is unrotated, but `selector_rotation` is baked into
EVERY `CHAOS_LEVELS` entry (`LOW` already includes it; `MEDIUM`/`HIGH`
only add to it). That means the very first `click()` on the login button
always fails with `SELECTOR_NOT_FOUND` — the element is never live long
enough under a matching selector for `componentRemount.jsx` to ever
detach anything from it. `DETACHED_FROM_DOM` could, at best, only appear
on the RETRY click after a successful heal — a narrow, low-probability
window, not a reliable reproduction path. Same "isolate one variable"
instinct that shaped Shadow DOM's decoupling in Sprint 1: right now
there's no way to run `component_remount` WITHOUT `selector_rotation`
also being active and dominating the failure.

**First proposal: a `NONE` chaos level (zero mechanisms).** Rejected in
direct discussion, for a sharp reason: it conflates two different
things that only looked similar. A chaos level is meant to name an
official, cumulative research scenario (`LOW`/`MEDIUM`/`HIGH`, feeding
the Sprint 7/8 benchmark table) — "zero chaos" is a legitimate scenario
in that sense, but "let me isolate one specific mechanism for
development verification" is a completely different need that just
happens to also want zero mechanisms IN THIS ONE CASE. `NONE` would only
solve isolating `component_remount` specifically. The moment a future
need arises — e.g. "Shadow DOM + Component Remount, without DOM
Mutation" — `NONE` provides nothing; a new named level would have to be
invented for every such combination, which is exactly the kind of
special-casing `CHAOS_LEVELS`'s dict design was built in Sprint 1 to
avoid.

**Resolution: mechanism overrides, not a new level.** Clarified two
classes of mechanism, formalized in `chaosConfig.js`'s module docstring:

- **Core mechanisms** (`selector_rotation`, `dom_mutation`, `async_delay`)
  — the ones `CHAOS_LEVELS` cumulatively ladders through. This class and
  the ladder itself are UNCHANGED by this decision.
- **Independent mechanisms** (`shadow_dom`, `component_remount`, and
  future additions) — already handled by their own flags since Sprint 1
  (Shadow DOM) and Sprint 6A (Component Remount).

The actual gap was that core mechanisms had no equivalent to "force this
one off/on regardless of level." Added `applyMechanismOverrides()` +
optional per-mechanism env vars (`VITE_OVERRIDE_SELECTOR_ROTATION`,
`VITE_OVERRIDE_DOM_MUTATION`, `VITE_OVERRIDE_ASYNC_DELAY`) — each
strictly optional, absent means "use whatever the level already
implies," so every existing Sprint 1-6 run is completely unaffected.
This generalizes to ANY future combination without inventing new named
levels: `LOW + component_remount, rotation forced off` today,
`MEDIUM + shadow_dom, dom_mutation forced off` next month, without
touching `CHAOS_LEVELS` itself either time.

**Explicitly scoped as development/verification-only, never for the
official benchmark.** `CHAOS_LEVELS`'s three named scenarios remain the
only thing Sprint 7/8's benchmark runner should ever configure via plain
`CHAOS_LEVEL` — overrides exist so a human isolating one specific
question during development doesn't need to invent a level for every
such question, not so the benchmark gains a combinatorial explosion of
level×override configurations to report on.

**To verify `DETACHED_FROM_DOM` in isolation**, the recommended
configuration is now:
```bash
# chaos_app/.env
VITE_CHAOS_LEVEL=LOW
VITE_OVERRIDE_SELECTOR_ROTATION=false
VITE_COMPONENT_REMOUNT_ENABLED=true
```
This makes `LoginForm`'s `btn-login` selector stable (no rotation), so
the very first `click()` actually acquires a live element — giving
`componentRemount.jsx`'s repeating remount a real chance to detach it
mid-action, rather than the click failing on `SELECTOR_NOT_FOUND` before
any element was ever held at all.

**Honest caveat, stated up front rather than discovered by surprise
later:** even with this isolation, Playwright's own actionability retry
loop may frequently just re-resolve the (rotated-away-then-back... no,
here: unrotated but remounted) element on its next check and succeed
without ever producing a distinct "not attached" error — because
`click()`'s actual dispatch window is only a few milliseconds wide
against a 200-800ms remount interval. A `DETACHED_FROM_DOM`-shaped
failure may require several runs to actually observe, or may turn out to
need a shorter remount interval to reproduce reliably during
verification specifically (as opposed to the interval chosen for
*realism* in the mechanism's normal/default use). This is itself a
legitimate, useful empirical question for the live verification session
to answer — not a design flaw to pre-emptively "fix" before ever
observing real behavior.

### [Follow-up] Naming/philosophy note (flagged for later, not an immediate change)

Raised in the same discussion, worth recording even though it isn't
actionable yet: `CHAOS_LEVEL` originally meant "how much chaos" (Sprint
1's LOW→HIGH difficulty ladder). Between Shadow DOM (Sprint 1),
Component Remount (Sprint 6A), and now mechanism overrides, it's
increasingly describing "which named research scenario is configured"
rather than a literal difficulty gradient. Not urgent to rename or
restructure anything now — `LOW`/`MEDIUM`/`HIGH` still read naturally
and the Sprint 7/8 benchmark table depends on that naming being stable —
but worth revisiting the framing in documentation (not the code) once
enough independent mechanisms exist that "level" no longer intuitively
describes what's actually being configured. A candidate future framing:
`CHAOS_LEVEL` as a "predefined research scenario," with independent
mechanisms and overrides as orthogonal lenses layered on top — matching
how the project has actually evolved from a self-healing framework demo
into an experimentation platform. Filed as a documentation consideration
for a future sprint, not a Sprint 6 action item.

### [Verification] `LOW + selector_rotation forced off + component_remount` isolation works as designed — but a full run passed with an empty log

First run with the isolation configuration above (`LOW`,
`VITE_OVERRIDE_SELECTOR_ROTATION=false`, `VITE_COMPONENT_REMOUNT_ENABLED=true`)
completed in 12s with both tests PASSING and `healing_decisions.log`
completely empty. Not a bug in `decision_logger.py` (already unit
tested, and pure file I/O with no branching that could silently no-op) —
`log_decision()` is only ever called from inside `Healer.attempt_heal()`,
which is only ever called when `click()`/`fill()` actually raises a
`PlaywrightTimeout` in the first place. With `selector_rotation` off,
`username`/`password`/`btn-login` are stable selectors, so the very
first `click()`/`fill()` succeeded every time — the Healer was never
invoked at all, so there was nothing to log. The dramatically shorter
run time (12s vs. the usual ~190s) is itself confirming evidence: no
timeouts occurred anywhere in the run.

This also confirms the hypothesis flagged as a caveat when the isolation
config was designed: `component_remount`'s default 200-800ms interval
did not happen to collide with either test's click/fill window in this
particular run. Not surprising — a `click()`'s actual dispatch is only a
few milliseconds wide against an interval two orders of magnitude
larger, so a genuine collision within one run is a real possibility, not
a certainty.

**Made the interval configurable rather than re-running blindly or
hand-editing the constant.** `ComponentRemountWrapper` now accepts
optional `minDelayMs`/`maxDelayMs` props (default unchanged: 200-800ms,
the "realistic" range), threaded through from two new optional env vars,
`VITE_COMPONENT_REMOUNT_MIN_MS` / `VITE_COMPONENT_REMOUNT_MAX_MS`. Same
philosophy as every other tunable in this project (`AutonomousPolicy`,
chaos levels, mechanism overrides): a hardcoded constant that someone
would otherwise have to edit and revert by hand for a one-off
verification session becomes a documented, optional, reversible env
var instead. Setting both to something like `50`/`150` for a
verification session makes a collision far more likely within a single
run, without touching the mechanism's realistic defaults for normal use.

### [Decision] + [Implementation] Deterministic MOUSEDOWN trigger, replacing the "tighten the timer" instinct

After confirming the isolation config worked exactly as designed
(`LOW` + `selector_rotation` forced off + `component_remount` on) but a
full test run passed cleanly in 2.52s even with a 50-150ms interval, the
obvious next instinct — "try an even shorter interval, e.g. 10-30ms" —
was raised and deliberately rejected in favor of a different approach,
for a reason worth recording precisely.

**Why not just tighten the interval further:** any timer-based interval,
however short, keeps the question probabilistic — "did the random timer
happen to fire during the click's narrow dispatch window?" A pass at
10-30ms is ambiguous evidence: it could mean Playwright is genuinely
resilient to this failure mode, or it could simply mean this run didn't
get unlucky. A failure at 10-30ms would be equally ambiguous in the
other direction. This is structurally the same problem as papering over
a flaky test by increasing a `sleep()` until it stops failing — it can
work, but it teaches you almost nothing about WHY, and doesn't reliably
replicate. Same "isolate one variable" instinct that has recurred all
sprint (Shadow DOM decoupling in Sprint 1, the rejected `NONE` level,
mechanism overrides): the actual variable worth isolating here isn't
"how short can the interval get," it's "what happens if the element is
replaced at the EXACT moment an interaction begins" — a fundamentally
different, answerable question.

**Decision: add `RemountTrigger.MOUSEDOWN`**, a deterministic trigger
alongside the existing `RemountTrigger.TIMEOUT`. Implementation attaches
a native `mousedown` handler directly to the wrapped element and bumps
the remount `key` synchronously the instant that event fires — no
interval, no randomness. React 18 flushes discrete event updates (like
`mousedown`) before the browser dispatches the next native event in the
same user gesture (`mouseup`, `click`), so by the time Playwright's click
sequence reaches those later events, the OLD DOM node should already be
torn down and a new one mounted in its place. This turns "will a random
timer ever collide with a click?" into "what specifically happens when
detachment occurs at the most adversarial possible moment?" — a
deterministic experiment instead of a probabilistic one.

**A genuinely useful technical hypothesis this also tests:** Playwright's
`click()` dispatches low-level mouse events via CDP at specific page
COORDINATES (like a real user), rather than holding a persistent
reference to a specific DOM node the way e.g. Selenium's `WebElement`
does. If a replacement button renders at the same screen position, the
browser's native hit-testing may simply deliver `mouseup`/`click` to the
NEW node without Playwright ever noticing a swap happened — which would
be a plausible explanation for why the probabilistic `TIMEOUT` runs
haven't produced a visible failure so far. `RemountTrigger.MOUSEDOWN`
gives this hypothesis a fair, deterministic test.

**Explicitly framed as a genuine finding either way, decided before
seeing the result:** if `MOUSEDOWN` reliably produces a
`DETACHED_FROM_DOM`-classifiable Playwright error, Sprint 6B has a real,
reproducible case to build `DetachedFromDomCollector` against. If it does
NOT — even at this maximally adversarial, zero-timing-luck setting —
that is not a failed sub-sprint. It would mean Playwright's
actionability/dispatch pipeline is substantially more resilient to
React `key`-based remounts than the original mechanism design assumed,
and that future Chaos App mechanisms simulating this failure family
should target lower-level DOM mutation or raw browser event timing
rather than a React-level remount. Chaos App exists to simulate real
failure CLASSES, not to force one specific exception message out of
Playwright at any cost — discovering a limit of this particular
simulation approach is exactly the kind of result this project's
empirical, measure-first philosophy is supposed to produce, not a result
to keep pushing against.

### [Conclusion] Sprint 6A conclusion — hypothesis, experiment, finding, interpretation, decision

Recorded deliberately in this structure rather than as a narrative of
"what went wrong," because that's not what this is — it's the project's
first result that reads like a research finding rather than a feature
status update.

**Initial assumption:** `DETACHED_FROM_DOM` was expected to become the
second supported failure family after `SELECTOR_NOT_FOUND`, based on
direct Selenium/Salesforce Lightning experience (Sprint 2's original
`FailureType` design).

**Experiment:** Multiple `componentRemount.jsx` configurations attempted
to reproduce Playwright's `DETACHED_FROM_DOM` failure under controlled
conditions — a random-interval remount (200-800ms), tightened
progressively (100-300ms, then 10-30ms), and finally a deterministic
`mousedown`-triggered remount with zero timing randomness at all:

```
tests/chaos/test_chaos_login.py::TestChaosLogin::test_successful_login PASSED
tests/chaos/test_chaos_login.py::TestChaosLogin::test_invalid_credentials PASSED
2 passed in 2.62s
```

**Finding:** The experiments consistently failed to trigger an
observable `DETACHED_FROM_DOM` failure when PhoenixQA interacted with
the page exclusively through Playwright's `Locator` API — including at
the deterministic, zero-timing-luck setting, which rules out "the
random timer just never happened to collide" as an explanation.

**Interpretation:** Chaos App's mechanism design is not the likely
explanation — four independent, increasingly aggressive attempts,
ending in a deterministic zero-timing-luck trigger, is a lot of surface
area for a mechanism bug to hide in without ever once producing the
target error. A more precise explanation is available directly from
Playwright's own documentation: `Locator` re-resolves elements on every
actionability check, and per Playwright's own `Locator.click()`
reference, the action is simply retried if the target detaches
mid-check. `BasePage` is built entirely on `page.locator(...).click()/
.fill()`, never on `ElementHandle`/`page.$()`, so the exact failure
class Sprint 2's original design was anchored on targets a
reference-holding API this codebase never uses in the first place.

**Scope of this claim, stated precisely rather than generally:** this
result says PhoenixQA's specific interaction pattern (`Locator.click()`/
`.fill()` against a single remounted component, tested up to a
deterministic worst case) did not produce `DETACHED_FROM_DOM` in four
attempts. It does not claim `Locator` is immune to detachment failures
in general, under every Playwright version or interaction shape — see
the real counter-examples below, which is exactly why this is filed as
"deprioritized based on current evidence," not "resolved" or "proven
impossible."

Real "Element is not attached to the DOM" errors DO occur in
`Locator`-based Playwright suites, but the research surfaced three
narrower patterns than what `componentRemount.jsx` was simulating, none
of which are remediated the way PhoenixQA's healing pipeline currently
proposes fixes:
- Code that bypasses `Locator` entirely by storing a `page.$()`/
  `ElementHandle` result and reusing it later (Playwright issue #6244,
  and independently documented by third-party Playwright guides) — a
  `Locator` bypass, not a `Locator` failure; the fix is "stop bypassing
  `Locator`," not a selector swap.
- A narrow, version-specific `check()`/`uncheck()` edge case (Playwright
  issue #10477, v1.16.3, 2021), where the detachment happened in a
  post-action verification step, not the action itself — a framework bug
  fix outside test-author control.
- A genuine, currently-documented race (2026 community writeup, the
  Mergify Playwright flakiness catalog): the exact target element gets
  replaced in the sub-frame gap between the actionability check passing
  and the click event actually firing — remediated in practice by
  anchoring the locator to a stable ancestor so retry naturally resolves
  the replaced child, a locator *structure* change, not a selector
  *swap* (`SelectorReplacement`) and not cleanly a generic wait-and-retry
  either (`RetryStrategy` as currently declared in the Sprint 6
  `HealingAction` hierarchy).

**Decision:** `DETACHED_FROM_DOM` remains a real Playwright failure
type, but the evidence indicates it is not a high-value engineering
target for this project's `Locator`-based healing pipeline right now —
both because four escalating attempts couldn't observe it in PhoenixQA's
own interaction pattern, and because the real occurrences documented
elsewhere aren't remediated in a shape the current `HealingAction`
hierarchy models well. Sprint 6 therefore shifts focus toward failure
types that occur naturally in `Locator` workflows (`NOT_VISIBLE`,
`TIMEOUT_WAITING`) — `asyncDelay.js` already incidentally covers part of
`NOT_VISIBLE`, unformalized since Sprint 2, and Playwright's own
actionability model (visible/enabled/stable/receiving-pointer-events) is
documented to fail in exactly these two ways far more often than via
detachment — while documenting this finding for future reconsideration,
not discarding it. **Deprioritized, not resolved** — the distinction
matters: this is a call about where to spend engineering effort given
current evidence, not a claim that the failure type has been eliminated
or proven not to exist. Which of the two remaining candidates becomes
the actual next target is an open decision, not yet made — see TODO.

**What this does NOT invalidate:** Decisions #1-4 from Sprint 6's
pre-coding gap analysis (action-recovery reframing, polymorphic
`ContextCollector`, split prompt modules, the `HealingAction` hierarchy)
remain sound regardless of which failure type Sprint 6B onward actually
targets — they were designed to generalize across `DETACHED_FROM_DOM`/
`NOT_VISIBLE`/`TIMEOUT_WAITING` collectively, not specifically around
`DETACHED_FROM_DOM`. What changes is only WHICH of the three remaining
failure types gets the next vertical slice.

Sources consulted:
- https://playwright.dev/docs/api/class-locator
- https://playwright.dev/docs/actionability
- https://playwright.dev/docs/input
- https://playwright.dev/dotnet/docs/api/class-elementhandle
- https://github.com/microsoft/playwright/issues/6244
- https://github.com/microsoft/playwright/issues/10477
- https://github.com/microsoft/playwright/issues/19330
- https://mergify.com/blog/playwright-auto-wait-element-rerenders

See `docs/gaps.md` Gap #4 (updated) and `docs/architecture-decisions.md`
for the resulting scope note.

## [Follow-up] Process reflection — Chaos App as a research platform, not just a test target (Sprint 6A)

Worth naming explicitly, the same way Sprint 5's "process reflection"
named the project's inverted SDLC — this is an observation about how
the project is maturing, not a technical decision in itself.

Every mechanism built into Chaos App before Sprint 6A existed to serve
PhoenixQA — give the healer something real to heal. `selector_rotation`,
`dom_mutation`, `async_delay`, `shadow_dom`: each one exists because
PhoenixQA needed a failure to practice recovering from. Sprint 6A's
`DETACHED_FROM_DOM` investigation inverted that relationship for the
first time. `componentRemount.jsx` was built to test a hypothesis about
*Playwright itself* — "does `Locator` behave the way Selenium-era
intuition about stale elements assumes it does, for this project's
specific interaction pattern" — not to hand PhoenixQA a healing target.
The result is a finding about the tool the whole project is built on
top of, not about PhoenixQA's own code.

This matters beyond the one failure type. Early sprints followed a
consistent shape: "PhoenixQA needs a mechanism, so build one." Sprint 6A
followed a different shape: "run a controlled experiment, and let the
result — whatever it is — decide the next architectural move." That's
the difference between extending a framework and operating a research
platform that happens to produce a framework as one of its outputs.
Concretely, this means Chaos App's mechanisms are no longer read as
"inputs PhoenixQA consumes" alone — they're also experimental apparatus
that can produce evidence about Playwright's own behavior, and that
evidence can and did change the roadmap, not just get logged as a note.

The four-step discipline this required — form a hypothesis, build a
controlled experiment escalating toward a deterministic case, treat a
clean null result as real information rather than a problem to route
around, and change the plan based on what was actually observed rather
than what the roadmap already said — is a more mature posture than
defending a pre-written sprint plan against inconvenient data would have
been. Worth carrying forward explicitly into however `NOT_VISIBLE`/
`TIMEOUT_WAITING` gets investigated next: build the experiment first,
let the result choose the strategy, not the other way around.

---

## Sprint 6B (pre-coding) — classifier diagnostics before choosing a collection target

### [Decision] Investigate before choosing between `NOT_VISIBLE` and `TIMEOUT_WAITING`

Following through on the previous section's own closing line. Before
picking a Sprint 6B target, a structural concern was raised: `TIMEOUT_WAITING`
is defined as "never reached an actionable state," which is close to a
superset of what `NOT_VISIBLE` means ("in DOM, but hidden"). If
Playwright's own error messages can't reliably distinguish these two at
the point `classify_playwright_error()` runs, choosing between them as
separate top-level `FailureType` values would repeat Gap #5's original
problem — a classifier that can't actually tell its own categories
apart — one layer deeper than the `fill()`/`click()` message-shape gap
found in Sprint 4.

**Decision:** run small, targeted diagnostic experiments against real
Playwright output before deciding anything architectural. Same standing
rule adopted after Sprint 6A (see `docs/architecture-decisions.md`,
"Documentation structure"): don't generalize from documentation or
plausible-sounding reasoning when the real message shape can just be
captured directly. Each diagnostic below is a throwaway test file
(`tests/chaos/test_diagnostic_*.py`), deleted immediately after its
result was captured — never part of the permanent suite.

### [Verification] Real production logs: `click()` and `fill()` `SELECTOR_NOT_FOUND` messages are identical, and reason-less

Before running anything new, checked what real (not hand-crafted)
`SELECTOR_NOT_FOUND` messages already sitting in `healing_decisions.log`
actually look like, for both actions:

```
click(), selector never resolves:  "waiting for locator(\"[data-testid='btn-login']\")"
fill(),  selector never resolves:  "waiting for locator(\"[data-testid='username']\")"
```

Both bare, both identical in shape, no trailing "reason" text of any
kind. This is a direct correction of a detail assumed since Sprint 2:
the original hand-crafted `click()` test sample used in
`test_context_collector.py` (`"...to be visible"` appended) turns out to
never have matched real `click()` output for a genuinely non-resolving
selector — it was fictional in the same way the original `fill()`
assumption was, before Sprint 4 caught that one. Neither hand-crafted
sample was malicious or careless; both were reasonable guesses that
happened to be wrong in the same direction, and both were only caught by
checking real output.

### [Verification] `async_delay`'s current implementation collides with `SELECTOR_NOT_FOUND`

Isolated `async_delay` alone (`VITE_CHAOS_LEVEL=HIGH`,
`VITE_OVERRIDE_SELECTOR_ROTATION=false`, `VITE_OVERRIDE_DOM_MUTATION=false`)
and captured a real timeout against `AddItemForm`'s confirmation message
with a deterministic 100ms `wait_for(state="visible")` — well under the
mechanism's 300-2000ms delay window, so this reliably times out every
run rather than depending on luck:

```
'Locator.wait_for: Timeout 100ms exceeded.\nCall log:\n  - waiting for locator("[data-testid=\'item-added-confirmation\']") to be visible\n'
```

This message contains `"waiting for locator"`, so today's classifier
(`if "waiting for locator" in message: return SELECTOR_NOT_FOUND`)
returns `SELECTOR_NOT_FOUND` for it — even though the selector is
completely correct; the element simply isn't in the DOM yet.

Root cause, found by reading `AddItemForm.jsx` directly: the confirmation
is rendered conditionally (`{showConfirmation && <p>...}`), so the
element genuinely does not exist in the DOM at all until it's ready —
architecturally identical, from Playwright's perspective, to a selector
that never matches anything. This is a real, distinct finding from the
message-shape question above: it means `async_delay` as currently built
cannot be used to produce a genuine "element exists but isn't actionable
yet" case — only a "conditionally-not-yet-mounted" case, which Playwright
cannot distinguish from `SELECTOR_NOT_FOUND` no matter how the classifier
is improved, because the information simply isn't in the call log. A
future chaos mechanism aimed at a true actionability case would need to
render the element into the DOM immediately and toggle a CSS/attribute
property (`display:none`, `disabled`, etc.) instead of conditionally
mounting it.

### [Verification] `fill()` reports a granular reason once the locator resolves

Self-contained diagnostic via `page.set_content()` — no running Chaos
App needed — testing `fill()` against a `disabled`, a `display:none`,
and a `readonly` input, each with a 100ms timeout:

```
disabled:  "... - attempting fill action\n    ... element is not enabled\n  - retrying fill action ..."
hidden:    "... - attempting fill action\n    ... element is not visible\n  - retrying fill action ..."
readonly:  "... - attempting fill action\n    ... element is not editable\n  - retrying fill action ..."
```

All three resolve the locator first (`"locator resolved to <input .../>"`,
not shown truncated above) and only then report a specific, distinct
reason. This directly answers the open question from the previous
section: `fill()` DOES support the same granular reporting `click()`
does — the earlier assumption (Sprint 4) that `fill()`'s bare message
meant it never reports a reason was itself incomplete. What Sprint 4
actually observed was the *no-resolution* case (`SELECTOR_NOT_FOUND`);
nobody had yet tested `fill()` against a resolved-but-not-actionable
element to see whether the reason-reporting behavior also applied there.

### [Verification] `click()`'s two remaining actionability reasons — `stable` and `receives events`

Same self-contained approach, testing `click()` against an animating
element (`stable`) and an element covered by a transparent overlay
(`receives events`):

**`receives events` — clean on the first attempt:**
```
"... element is visible, enabled and stable\n      - scrolling into view if needed\n      - done scrolling\n      - <div id=\"overlay\">...</div> intercepts pointer events ..."
```
Notably richer than the other four reasons — it names the specific
blocking element (`<div id="overlay">`), not just the condition.

**`stable` — took two attempts to observe correctly, and the failure
mode itself is informative.** First attempt used a CSS `@keyframes`
animation with default easing and a 200ms timeout — the test **passed**
(`click()` succeeded). Root cause: default CSS easing has near-zero
velocity at each keyframe boundary, so two consecutive animation-frame
samples can land close enough together to read as "stable" purely by
chance — the exact same category of problem as Sprint 6A's original
timer-based `component_remount` attempts (a probabilistic test that
can pass or fail depending on timing luck, teaching little either way).
Fixed by switching to a monotonic `requestAnimationFrame` loop with no
easing and no rest points, matching Sprint 6A's own lesson that a
deterministic trigger beats a probabilistic one:

```
"... element is not stable\n    - retrying click action\n      - waiting 20ms\n    ... element is not stable ..."
```

### [Conclusion] Five actionability reasons and one resolution boundary, fully evidenced

| Signal | Evidence source | Message shape |
|---|---|---|
| Locator never resolved | Real `healing_decisions.log` entries (`click()` and `fill()`) | `waiting for locator("...")` — nothing further |
| `enabled` | Diagnostic (`fill()` on `disabled`) | `element is not enabled` |
| `visible` | Diagnostic (`fill()` on `display:none`) | `element is not visible` |
| `editable` | Diagnostic (`fill()` on `readonly`) | `element is not editable` |
| `stable` | Diagnostic (`click()` on rAF-animated element) | `element is not stable` |
| `receives events` | Diagnostic (`click()` under a transparent overlay) | `<blocking element> intercepts pointer events` |

Every row above is either real production data or a captured live
Playwright exception — none inferred from documentation alone. This
confirms, empirically rather than by reading Playwright's actionability
docs and assuming they map cleanly onto `NOT_VISIBLE`/`TIMEOUT_WAITING`,
that Playwright's own model is genuinely two-stage: first "did the
locator resolve at all," then — only if it did — "which specific
readiness check is it failing." See `docs/gaps.md` Gap #5 (updated) and
Gap #12 for the resulting scope note, and the "Current Sprint 6
implication" section there for the candidate tree shape this evidence
points toward.

### [Follow-up] Model shape is evidenced, not yet decided

Deliberately not resolved in this entry: whether `FailureType` gets
restructured into a `FailureCategory`/`ActionabilityReason` split (or
some other concrete shape), what happens to `HealingAction`'s already-
declared `WaitStrategy`/`VisibilityStrategy` split under such a model,
and how `DETACHED_FROM_DOM` (Gap #4, deprioritized but not removed) fits
alongside a new "locator resolved vs. not" boundary. `docs/gaps.md`
intentionally stops short of committing to an enum shape — the evidence
above answers "does Playwright's call log support this distinction"
(yes, clearly), not "exactly how should PhoenixQA's types model it."
That's a separate, upcoming decision, to be made deliberately rather
than folded into this diagnostic entry.

---

## Sprint 6B (decision) — `FailureCategory` + `ActionabilityReason` model adopted

### [Decision] The model, as decided

Following a review round on the draft proposal, the model below is
adopted as the target design for the classifier, `ContextCollector`,
`HealingAction`, and the prompt layer. Not yet implemented in code — see
the `[Follow-up]` at the end of this entry for what's still open before
it can be.

```python
class FailureCategory(Enum):
    LOCATOR_RESOLUTION = "locator_resolution"  # locator did not resolve in time
    ACTIONABILITY = "actionability"            # locator resolved, an actionability check failed
    REFERENCE = "reference"                    # was actionable, then lost mid-action (dormant — see below)

class ActionabilityReason(Enum):
    VISIBLE = "visible"
    ENABLED = "enabled"
    EDITABLE = "editable"
    STABLE = "stable"
    RECEIVES_EVENTS = "receives_events"

@dataclass(frozen=True)
class ClassifiedFailure:
    category: FailureCategory
    action: Optional[str] = None                          # "click" / "fill" / etc.
    locator_resolved: Optional[bool] = None
    actionability_reason: Optional[ActionabilityReason] = None
    blocking_element: Optional[str] = None                 # only meaningful for RECEIVES_EVENTS
    raw_message: str = ""                                  # full call log, always retained — see Gap below
```

`classify_playwright_error()` is replaced by a genuinely different
function, not a patched version of the old one —
`parse_playwright_call_log(error) -> ClassifiedFailure`. This is a
structural parser of the call log's shape (presence/absence of
`"locator resolved to"`, presence of `"attempting ... action"` plus a
specific `"element is not X"` line, or `"... intercepts pointer
events"`), not a substring check on the whole message. Named as a
distinct function rather than a modified one because the shift from
"does this string contain X" to "what is the structure of this
multi-line log" is a rewrite in kind, not a patch — same distinction
this file has drawn before for `HealingProposal → ProviderResult`
(Sprint 5).

### [Decision] `HealingAction` gains one merged type instead of two

`ActionabilityStrategy` replaces the two separately-declared
`WaitStrategy`/`VisibilityStrategy` from Sprint 6's original pre-coding
decision — one `HealingAction` subtype covering all five
`ActionabilityReason` values, carrying enough structure to say not just
*why* the action failed but *what kind of recovery* is being proposed:

```python
class ActionabilityStrategyKind(Enum):
    WAIT_AND_RETRY = "wait_and_retry"
    SCROLL_INTO_VIEW = "scroll_into_view"
    DISMISS_BLOCKER = "dismiss_blocker"
    FORCE_NOT_ALLOWED = "force_not_allowed"
    NO_SAFE_RECOVERY = "no_safe_recovery"

@dataclass
class ActionabilityStrategy(HealingAction):
    reason: ActionabilityReason
    strategy: ActionabilityStrategyKind
    suggested_wait_ms: Optional[int] = None
    blocking_element: Optional[str] = None
    explanation: Optional[str] = None
```

Reasoning for the added `strategy` field, beyond `reason` alone: a
single `ActionabilityReason` doesn't imply a single fix.
`VISIBLE` alone could plausibly mean "wait," "scroll into view," "expand
a collapsed section," or "dismiss an overlay" — collapsing all of these
into one implicit `suggested_wait_ms`-only shape (the original Sprint 6
sketch) would silently narrow every actionability heal to "just wait
longer," which is often wrong. `SelectorReplacement` and (dormant)
`RetryStrategy` are otherwise unchanged from Sprint 6's original
declaration.

### [Decision] `ContextCollector` gets three collectors, named after the category boundary, not the diagnosis

```
phoenix/collector/collectors/
├── locator_resolution_collector.py   # replaces selector_collector.py's exclusive claim to this path
├── actionability_collector.py        # one collector, all five reasons — see rationale below
└── reference_collector.py            # dormant, see REFERENCE decision below
```

`LocatorResolutionCollector`, not `SelectorCollector` — this is the one
naming correction carried over directly from Sprint 6B's own diagnostic
finding, not a stylistic preference. Sprint 6B's `async_delay` diagnostic
showed that "locator never resolved" has at least three plausible real
causes (selector genuinely changed, element conditionally not yet
mounted, application in an unexpected state) that Playwright's message
cannot distinguish between. Naming the category `SELECTOR` would have
silently re-encoded the exact assumption Sprint 6B's evidence just
weighed against: that an unresolved locator implies a selector problem,
which is only sometimes true. `LOCATOR_RESOLUTION` names the observation
(the locator didn't resolve) without presupposing the diagnosis.

`ActionabilityCollector` stays a single collector across all five
reasons, not five separate ones — the collection logic (grab
`blocking_element`'s context when `RECEIVES_EVENTS`, maybe two position
samples over time for `STABLE`) differs by *field*, not by needing a
structurally different gathering strategy per reason, unlike the
original four-way `FailureType` split where `SELECTOR_NOT_FOUND` and
`DETACHED_FROM_DOM` genuinely needed different data entirely.

### [Decision] `REFERENCE` stays in the model as a dormant category, not removed

`DETACHED_FROM_DOM`'s Sprint 6A deprioritization (Gap #4) raised the
question of whether keeping a third `FailureCategory` for something with
no active collector is worth the conceptual weight. Resolved: yes, keep
it, but explicitly dormant. `REFERENCE` is not the same thing as
`LOCATOR_RESOLUTION` (never resolved) or `ACTIONABILITY` (resolved, not
ready) — it names "was actionable, then lost mid-action," a genuinely
distinct failure shape even though Sprint 6A found it architecturally
rare for this project's `Locator`-based interaction pattern.
`ReferenceCollector` is declared but intentionally has no implementation
plan — no work is scheduled against it until a real `Locator`-based
reproduction or production case justifies it. This mirrors how
`FailureType`'s original four members were declared in Sprint 2 before
three of them had real strategies — declaring the shape without
building it is a repeated, deliberate pattern in this project, not new
here.

### [Decision] `HealingContext` gets flat fields, not a nested `ClassifiedFailure`

`ClassifiedFailure` is the classifier's own return type — internal to
the classify → collect handoff. `HealingContext` (read by
`decision_logger.py`, `safe_mode.py`'s terminal display, and eventually
the prompt layer) gains `category: FailureCategory` and
`actionability_reason: Optional[ActionabilityReason]` as direct fields,
replacing today's single `failure_type: FailureType`, rather than
embedding `ClassifiedFailure` as a nested object. Reasoning: every
existing reader of `HealingContext.failure_type` accesses it as a flat
field; nesting would mean every call site changes shape (`context.failure_type`
→ `context.classified.category`) instead of just changing the field's
type at the same access path (`context.failure_type` → `context.category`).
Consistent with how `HealingContext` has stayed a flat dataclass since
Sprint 0 rather than accumulating nested structure.

### [Decision] Breaking change internally, compatibility label in the log

No `FailureType`-shaped compatibility adapter is kept in the internal
model — `category`/`actionability_reason` fully replace `failure_type`
in `HealingContext`, `ContextCollector`, and everywhere else code reads
it. Reasoning, stated directly: `Healing History` (Sprint 7) and the
benchmark runner (Sprint 8) will persist whatever shape exists at the
time they're built — carrying the old, now-known-to-be-wrong
`FailureType` model forward "for compatibility" would let an
already-corrected mistake calcify into a database schema, which is a
much more expensive place to fix it than a Python dataclass today. Same
reasoning already applied once in this project to justify the Sprint 5
`HealingProposal → ProviderResult` change rather than accreting optional
fields onto the old shape.

`healing_decisions.log`, however, keeps a flat, human-readable label
alongside the new structured fields, specifically for log-reading and
the eventual Allure dashboard's grouping/filtering:

```json
{
  "failure_category": "actionability",
  "actionability_reason": "stable",
  "failure_label": "actionability:stable",
  "...": "..."
}
```

`failure_label` is a derived, denormalized convenience field
(`f"{category.value}:{reason.value}"` when a reason exists, else just
`category.value`) — not a second source of truth, not a revival of
`FailureType`. Existing log entries written under the old
`"failure_type"` key are left as historical record, unmigrated; no
retention/migration policy is defined for `healing_decisions.log`
regardless (see `docs/known-limitations.md`'s existing note on this).

### [Follow-up] Gap #13 (NEW) — the model is a text-log parser, not a stable API contract

Named explicitly, not left as an aside in prose: every signal
`parse_playwright_call_log()` depends on (`"locator resolved to"`,
`"attempting ... action"`, `"element is not X"`, `"... intercepts
pointer events"`) is Playwright's human-readable diagnostic text, not a
documented, versioned API. Nothing prevents a future Playwright release
from rewording any of these lines, and no compatibility guarantee exists
either way — this project has already found two of its own hand-crafted
message assumptions wrong (Sprint 4's `fill()` shape, Sprint 6B's
`click()` `SELECTOR_NOT_FOUND` shape) without Playwright changing
anything; a real Playwright version bump is at least as capable of
invalidating today's parser. Filed as **Gap #13** in `docs/gaps.md` —
mitigation is procedural, not a design fix that removes the risk:
`ClassifiedFailure.raw_message` always retains the full original call
log precisely so a parsing miss degrades to "unclassified, here's the
raw text" rather than a silent wrong answer, and any
`pip install --upgrade playwright` is worth a manual spot-check against
a live run, not just a green CI, until Playwright ships something more
structured (a documented candidate: filing feedback with Playwright
requesting structured actionability metadata on `TimeoutError`, noted
here as a future-ideas candidate, not a current action item).

### [Follow-up] Gap #14 (NEW) — `LocatorResolutionCollector` cannot yet distinguish *why* a locator never resolved

Named as a genuinely open problem, not solved by the rename above.
Renaming `SELECTOR` to `LOCATOR_RESOLUTION` correctly stops the category
name from presupposing "selector is broken" — but it doesn't give
`LocatorResolutionCollector` any actual way to tell apart the three
plausible causes Sprint 6B's `async_delay` diagnostic surfaced (selector
genuinely changed, element conditionally not yet mounted, application in
an unexpected state), because Playwright's message is identical in all
three cases (`"waiting for locator(...)"`, nothing further). Filed as
**Gap #14**. Not blocking adoption of the model above — `SelectorReplacement`
remains a reasonable default action for this category until a better
signal is found — but tracked explicitly so PhoenixQA doesn't quietly
"fix" a correct selector because the real cause was a conditionally-mounted
element with a too-aggressive test timeout, which Sprint 6B's own
`async_delay` investigation showed is a real, not hypothetical, risk. No
resolution proposed here; a plausible future direction (DOM polling
after the timeout fires, to see whether the element appears shortly
after, distinguishing "would have resolved given more time" from "never
would have") is noted as a candidate but not committed to.

### [Follow-up] What's still open before implementation can start

This entry decides the model shape; it does not implement it. Before
`phoenix/collector/collectors/locator_resolution_collector.py` and
`actionability_collector.py` get written, the same sequencing discipline
Sprint 6 committed to at the start (vertical slices, live verification
before declaring a sub-sprint done) still applies — classifier rewrite
first, verified against real captured call logs (already have five of
six actionability reasons' real shapes from Sprint 6B; `REFERENCE`
intentionally has none, by design), before collector or prompt work
begins.

### [Implementation] `parse_playwright_call_log()` written and verified — first vertical slice done

`phoenix/collector/failure_classifier.py` now contains the full new
model — `FailureCategory` (gained a fourth member, `UNKNOWN`, not
explicitly named in the decision above but a direct, necessary carry-over
of the old `FailureType.UNKNOWN` safety net for non-Playwright exceptions
and unrecognized message shapes), `ActionabilityReason`,
`ClassifiedFailure`, and `parse_playwright_call_log()` itself — living
alongside the old `FailureType`/`classify_playwright_error()`,
deliberately not yet removed. Removing the old model now would break
`base_provider.py`'s `HealingContext` and `context_collector.py`, which
still depend on it; per this project's own vertical-slice discipline, the
classifier gets verified in isolation before anything downstream is
touched, rather than changing the classifier and its callers in one
undifferentiated pass. Both are explicitly marked `DEPRECATED` in the
module docstring so this coexistence reads as a known, temporary state,
not an oversight.

**`tests/unit/test_failure_classifier.py` is the first classifier test
file in this project's history built entirely from verbatim, real
captured Playwright output**, not hand-crafted samples — every message
is one of the actual diagnostic captures from Sprint 6B's own
investigation (two pulled directly from real `healing_decisions.log`
entries, six from the throwaway diagnostic tests), reproduced exactly as
observed. This directly closes the loop on a pattern that had repeated
twice already in this project (Sprint 4's `fill()`/`click()` gap, Sprint
6B's own discovery that Sprint 2's original hand-crafted `click()` sample
never matched real output either) — this is the first time the
classifier's tests cannot be wrong about what Playwright actually says,
because they're built from what Playwright actually said.

**Verified: 12/12 new tests pass, 66/66 full unit suite passes.** Ran
both the new file in isolation and the complete `tests/unit/` suite —
every pre-existing test, including the old, still-live
`TestClassifyPlaywrightError*` classes in `test_context_collector.py`,
passed unchanged. Confirms the deprecated/new coexistence is genuinely
inert — adding the new model alongside the old one changed nothing about
existing behavior, exactly as intended for a vertical slice that isn't
supposed to touch downstream code yet.

### [Implementation] `ContextCollector`/`HealingContext` switched over to the new model

Second vertical slice, immediately following the classifier-only one
above. `HealingContext` (`base_provider.py`) now carries `category:
FailureCategory` and `actionability_reason: Optional[ActionabilityReason]`
directly, replacing `failure_type: FailureType`. `ContextCollector.collect()`
calls `parse_playwright_call_log()` and routes on
`FailureCategory.LOCATOR_RESOLUTION`; `ACTIONABILITY` and the dormant
`REFERENCE` category still raise `NotImplementedError`, now naming
`actionability_collector.py` as the next planned file rather than
referencing the old enum. `decision_logger.py` writes `failure_category`
+ `actionability_reason` + a derived `failure_label`
(`"actionability:stable"`-shaped, or just the category name when there's
no reason) — exactly the format decided in Sprint 6B.

Every real consumer of the old model was found by grepping the whole
codebase for `failure_type`/`FailureType` beforehand, not guessed at:
`base_provider.py`, `context_collector.py`, `decision_logger.py`, plus
three test files (`test_context_collector.py` — the old
`TestClassifyPlaywrightError*` classes removed outright, fully
superseded by `test_failure_classifier.py`; `test_healer.py` and
`test_decision_logger.py` — construction helpers updated to the new
fields). One new test added
(`test_actionability_context_produces_combined_failure_label`),
confirming the `"category:reason"` log format actually gets written.

**Verified: 59/59 full unit suite passes at the time** (66 before this
slice − 8 removed deprecated classifier tests + 1 new `failure_label`
test = 59). Zero regressions in `test_healer.py`, `test_base_page.py`,
`test_autonomous_policy.py`, or any other file that doesn't touch the
classifier directly.

**Bug found by re-verification, not by a failing test:** the commit for
this slice deleted `FailureType`/`classify_playwright_error()` from
`failure_classifier.py` in the file handed off for review, but the
version actually applied and committed still contained the old,
now-fully-unused `FailureType` class as dead code — nothing imported it
anymore (confirmed by a fresh grep across the whole codebase after the
fact), so every test still passed, and the omission went unnoticed for
two full commits. Caught only when returning to this section of
`LEARNINGS.md` to write the still-missing implementation entry and
finding the file didn't match what was already documented as done —
same category of bug as Sprint 2's rotation-suffix regex and Sprint 5's
hardcoded log mode: looks completely fine by every test that runs, and
only surfaces by actually checking the artifact against what was
claimed about it, not by any test failing. Fixed in the same change that
adds this entry — the dead `FailureType` block is now actually gone.
**Practical lesson, worth naming explicitly:** "the tests pass" was never
sufficient evidence that a deletion in a handed-off file was actually
applied — a positive check (grep confirming the thing is really gone) is
categorically different from an absence of test failures, and this
project has now hit that gap in coverage more than once.

### [Implementation] `HealingAction` hierarchy — narrow, behavior-preserving migration

Third vertical slice. Following a review of the draft plan, scoped
deliberately narrow: introduce `HealingAction`/`SelectorReplacement`/
`ActionabilityStrategy`/`RetryStrategy` (new file,
`phoenix/healing/actions.py`) and migrate the existing
`FailureCategory.LOCATOR_RESOLUTION` path from `HealingProposal`/
`ProviderResult.proposal` to `SelectorReplacement`/`ProviderResult.action`
— without implementing `ActionabilityCollector` or any actionability
recovery behavior yet. `HealingProposal` is deleted, not aliased —
consistent with the "no permanent compatibility adapter" pattern already
applied twice in this sprint (the classifier slice, the `ContextCollector`
slice), rather than introducing a fresh temporary-alias pattern only to
remove it again next commit.

Every real consumer, found by grep, updated in the same change:
`base_provider.py` (`ProviderResult.action: HealingAction`),
`response_parser.py` (returns `SelectorReplacement`, same field names
and defensive parsing behavior, just a new return type),
`ollama_provider.py` (`ProviderResult(action=..., ...)`),
`decision_logger.py` (`action: HealingAction` parameter, still reading
`SelectorReplacement`-specific fields directly — intentionally not
written generically yet, since nothing else reaches this function today;
generalizing it is real future work, not something to guess the shape of
now), `safe_mode.py` (`request_human_review(context, action)`), and
`healer.py` (`result.action` throughout both `_attempt_heal_safe` and
`_attempt_heal_autonomous`).

**New, deliberate behavior, not just a rename:** both `Healer` methods
now check `isinstance(action, SelectorReplacement)` immediately after
receiving `result.action`, before touching any selector-specific field,
and raise `HealingRejectedError` naming the actual unsupported type if
the check fails. Today this is purely defensive — no provider produces
anything but `SelectorReplacement` — but it means a future
`ActionabilityStrategy` reaching `Healer` before it's actually wired up
fails loudly with a clear message, rather than crashing on a missing
`.proposed_selector` attribute or silently being treated as a selector
fix. Two new tests protect this directly
(`test_unsupported_action_type_is_rejected_loudly` for Safe Mode,
`test_unsupported_action_type_still_consumes_budget` for Autonomous
Mode — the latter confirming a real attempt still counts against budget
even when Healer can't act on the result).

**Verified: 61/61 full unit suite passes** (59 before this slice + 2 new
unsupported-action-type tests = 61, confirmed by an actual run).

**What this does NOT include, deliberately, per the reviewed scope:** no
`ActionabilityCollector`, no `actionability_prompt.py`, no real
retry/wait/dismiss-overlay logic, no Chaos App changes. The goal of this
slice was narrowly "the pipeline stops being semantically tied to
`proposed_selector`" — nothing about actionability recovery itself.

### [Verification] Repo hygiene audit — proactive pass, not another chance discovery

Two dead-code slips had now been caught by chance in back-to-back
commits (the `FailureType` leftover two entries above, plus a smaller
one folded into that same fix). Given the project's own stated pace of
change through Sprint 6B, decided a systematic pass was worth doing
deliberately rather than continuing to rely on noticing things by
accident. Method: `pyflakes` across the whole codebase, plus
`pytest --collect-only` against the full `tests/` tree (not just
`tests/unit/`) to catch anything that fails to even collect.

Four findings, all fixed in the same pass:

1. **`phoenix/ai/ollama_provider.py`** — a duplicate consecutive import
   line, left over from an earlier "add this line" instruction that got
   applied as an addition instead of a replacement. Removed.
2. **`tests/unit/test_failure_classifier.py`** — docstring claimed the
   old classifier tests "are left in `test_context_collector.py`,
   unchanged" — stale since those deprecated test classes were removed
   two commits earlier (see "`ContextCollector`/`HealingContext`
   switched over to the new model" above). Corrected. An unused
   `ClassifiedFailure` import left over from an earlier draft was also
   removed.
3. **`phoenix/healing/autonomous_mode.py`** — docstring still read "TODO
   Sprint 5" even though Sprint 5 shipped Autonomous Mode in full, just
   never in this particular file (`autonomous_policy.py`/`healer.py`
   carry the real implementation). Corrected to point at where the real
   code actually lives rather than leave a five-sprint-old "not done"
   marker that no longer describes reality. File kept, not deleted, so
   this doesn't read as an unexplained removal in `git blame` — noted as
   safe to delete in a future pass if desired.
4. **`tests/chaos/test_diagnostic_actionability_reasons.py` and
   `test_diagnostic_fill_reason.py` deleted.** Both were explicitly
   marked THROWAWAY / "delete after capturing the result" in their own
   docstrings when written during Sprint 6B's diagnostic work — their
   findings are already fully captured in this file and in
   `test_failure_classifier.py`'s real-capture test data. Despite that
   explicit self-labeling, neither had actually been deleted across two
   further commits.

**Not touched, flagged for a separate decision, not urgent:**
`pages/chaos_login_page.py` (unused `Settings` import) and `__main__.py`
(unused `sys` import, a placeholder-less f-string) — both pre-existing
since Sprint 0/1, unrelated to Sprint 6B's work, low priority.

**Verified: 61/61 unit tests pass, 67/67 tests collect cleanly across
the full `tests/` tree** — up from needing the two now-deleted
`tests/chaos/` diagnostic files to also collect without error. No
behavior change anywhere in this pass; every fix is either dead code,
a stale comment, or a file that was never supposed to survive this long.

**Practical pattern, worth naming since this is the second time it's
been said explicitly in this file:** the two dead-code slips that
prompted this audit (the `FailureType` leftover, and the smaller one
folded into the same fix) were both caught by chance — by going back to
write a `LEARNINGS.md` entry and noticing the code didn't match what was
about to be documented as done, not by any test failing. A proactive
`pyflakes`/`--collect-only` pass is cheap and catches the same category
of mistake without waiting for a third chance discovery.

### [Implementation] `ContextCollector` router split — `BaseContextCollector`/`LocatorResolutionCollector`

Fourth vertical slice, and a pure structural refactor per Sprint 6
pre-coding Decision #2 — no behavior change, confirmed by moving the
existing `_collect_selector_context` body into
`collectors/locator_resolution_collector.py` verbatim rather than
rewriting it. New `phoenix/collector/collectors/` package:
`base_collector.py` (`BaseContextCollector` ABC, mirrors
`provider_factory.py`'s pattern), `locator_resolution_collector.py`
(the moved logic, including `tokenize_selector`).
`phoenix/collector/context_collector.py` is now a thin router:
classifies via `parse_playwright_call_log()`, delegates to
`LocatorResolutionCollector` for `FailureCategory.LOCATOR_RESOLUTION`,
raises `NotImplementedError` for `ACTIONABILITY`/`REFERENCE` exactly as
before, just phrased against the router's own collector map instead of
inline.

Test suite split to mirror the production split, rather than patched in
place: `test_context_collector.py` now tests ONLY the router
(delegation happens for `LOCATOR_RESOLUTION`, `NotImplementedError`
fires loudly for the other two categories — three new tests, none of
which existed before, since the router itself never had dedicated
tests). `tokenize_selector`'s tests moved unchanged into the new
`test_locator_resolution_collector.py`.

**Verified: 64/64 full unit suite passes** (61 before this slice − 5
`tokenize_selector` tests moved out of `test_context_collector.py` + 5
the same tests in their new file + 3 new router tests = 64, confirmed by
an actual run).

### [Decision] `RECEIVES_EVENTS` picked first among the five `ActionabilityReason` values

Fifth vertical slice — the first real `ActionabilityCollector`
implementation, following the same discipline as every other slice this
sprint: one collection strategy built and verified before the next is
started, not five built in parallel.

`RECEIVES_EVENTS` was chosen over the other four
(`VISIBLE`/`ENABLED`/`EDITABLE`/`STABLE`) for two independent reasons,
not one:

1. **Richest, most deterministic signal of the five.** Playwright's own
   call log *names the specific blocking element* for this reason
   (`"... intercepts pointer events"`) — unlike `VISIBLE`/`ENABLED`/
   `EDITABLE`, which only report that a condition failed, not what
   caused it. A collector for those three would have nothing but the
   target element itself to inspect; `RECEIVES_EVENTS` hands the
   collector a second, independently-checkable element for free.
2. **`STABLE` was deliberately passed over, not merely deprioritized.**
   Both Sprint 6A (`DETACHED_FROM_DOM` reproduction attempts) and Sprint
   6B's own diagnostic work already found timing-based reproduction
   unreliable — no deterministic Chaos App mechanism exists for
   "position stops changing" the way one now exists for "an element sits
   on top of another." Building `STABLE` first would have meant
   fighting the same non-determinism problem this project already
   deprioritized `DETACHED_FROM_DOM` over (see Sprint 6A), rather than
   applying that lesson.

Realism note, same style as the original four Chaos App mechanisms'
ranking (Sprint 1): cookie banners, modals, sticky headers, and stale
backdrops left behind by a closed dialog are common, everyday causes of
exactly this Playwright failure shape in real production frontends —
`RECEIVES_EVENTS` isn't just the easiest of the five to build, it's also
one of the more realistic.

### [Implementation] `pointerEventsOverlay.jsx` — a third independent Chaos App flag

New Chaos App mechanism, same pattern as `shadow_dom` and
`component_remount`: a THIRD flag independent of `CHAOS_LEVELS`
(`VITE_POINTER_EVENTS_OVERLAY_ENABLED`), not a new rung on the
LOW/MEDIUM/HIGH ladder. When active, a transparent, full-viewport
`<div>` (`data-testid="chaos-pointer-events-overlay"`, `position: fixed`,
`z-index: 9999`) renders as a sibling alongside the target element —
the target itself stays completely unmodified: same selector, same
visibility, same DOM position, same enabled state. Only pointer events
landing anywhere in the viewport are intercepted before they reach
whatever's underneath.

**Deterministic by design, continuing a pattern this sprint keeps
reapplying** (Sprint 6A's move from a probabilistic timer-based remount
trigger to a synchronous `mousedown` trigger; Sprint 6B's earlier move
from CSS-easing animation to a monotonic `requestAnimationFrame` loop
for its own diagnostic work): the overlay is present continuously while
active, not triggered on a timer or a probability roll. Every click
attempt anywhere in the viewport is guaranteed to be intercepted — zero
timing luck involved, and the HTML shape it produces matches exactly
what Sprint 6B's own diagnostic already proved live produces the
`RECEIVES_EVENTS` reason in the first place.

Wired onto the login submit button in `LoginForm.jsx`, wrapping the
existing `ComponentRemountWrapper` rather than replacing it — both
mechanisms now target the same button, deliberately: reusing the same
login flow across sprints (rather than picking a fresh element for each
new failure type) avoids confounding "new failure type behaves
unexpectedly" with "new UI scenario behaves unexpectedly" if something
doesn't verify cleanly on first try. `chaosConfig.js` gains
`pointerEventsOverlayEnabled` as a third orthogonal flag alongside
`shadowDomEnabled`/`componentRemountEnabled`, defaulting to `false` so
every existing Sprint 1-6A run is unaffected unless explicitly opted in.
The "Active chaos" debug panel (`App.jsx`) gains a matching status line,
same as every other mechanism before it.

### [Implementation] `ActionabilityCollector` — two independent blocker confirmations, not one

`phoenix/collector/collectors/actionability_collector.py` (new file).
`ContextCollector` now routes `FailureCategory.ACTIONABILITY` here
instead of raising `NotImplementedError` directly — the collector itself
still raises `NotImplementedError` for the four unimplemented reasons
(`VISIBLE`/`ENABLED`/`EDITABLE`/`STABLE`), now scoped one level deeper
than before, matching the same "explicit and loud, never a silent
fallback" convention this project has used since Sprint 2's
`SELECTOR_NOT_FOUND`-only scoping.

**Deliberately gathers two independent confirmations of the blocking
element, not one:**

1. `ClassifiedFailure.blocking_element` — the element Playwright's own
   call log already named, parsed by `parse_playwright_call_log()`
   (Sprint 6B decision).
2. An independent DOM probe via `document.elementFromPoint()`, evaluated
   at the target element's own bounding-box center — deliberately NOT
   trusting the call log text alone. Reasoning ties directly to Gap #13
   (named earlier in this same Sprint 6B section): the call log is
   Playwright's unversioned diagnostic wording, not a stable API
   contract. Keeping a second, independently-derived signal means a
   future prompt has both to reconcile — and a real disagreement between
   them becomes visible information for the LLM, not a silent gap —
   rather than the collector's own correctness resting entirely on one
   unverified text source.

If the DOM probe's own `elementFromPoint()` call returns the target
element itself (the overlay is gone by the time the probe runs, e.g. a
transient banner that's since dismissed), the collector does not
fabricate a second confirmation — `collector_metadata` simply carries
one source instead of two, and `dom_snapshot` says so honestly ("no
independent confirmation — target may be the topmost element") rather
than presenting partial information as if it were complete. Directly
protected by
`test_two_confirmations_can_be_compared_when_dom_probe_finds_nothing`.

**`HealingContext.collector_metadata` (new, optional field) carries the
richer structured data** — target/blocker `outerHTML`, bounding boxes,
computed style (`position`/`zIndex`/`pointerEvents`/`opacity`/`display`/
`visibility`) — rather than hardcoding `RECEIVES_EVENTS`-specific field
names onto the shared `HealingContext` dataclass. `dom_snapshot` stays a
short, human-readable summary for any collector that wants one (unaffected
by this addition); `collector_metadata` is where a future prompt will
actually read from. Kept deliberately generic rather than named after
this one reason — the exact shape `STABLE` or any other future reason
will need isn't known yet, and hardcoding fields for `RECEIVES_EVENTS`
now would bias that future design before there's evidence to justify it.

**Verified: 70/70 full unit suite passes** (64 before this slice + 6 new
— 2 for the `RECEIVES_EVENTS` context-gathering path, 4 parametrized
over the remaining `ActionabilityReason` values confirming each raises
`NotImplementedError` by name and never touches `page.evaluate()` before
failing = 70, confirmed by an actual run). `test_context_collector.py`'s
existing actionability routing test was updated in place (delegates to
`ActionabilityCollector` now, rather than asserting
`NotImplementedError` at the router level) — router test count itself
unchanged at 3, since the router's own contract ("route to the right
collector, or fail loudly if none exists") didn't change, only which
categories now have somewhere real to route to.

**Scope, stated explicitly per the reviewed plan, same as every other
slice this sprint:** this intentionally stops at context collection. No
`actionability_prompt.py`, no provider response handling for
`ActionabilityStrategy`, no actual recovery/retry logic — `Healer` still
has nothing that knows how to act on an `ACTIONABILITY` category context
once collected. That remains explicitly future work, not an oversight.

### [Decision] Scope of the actionability provider slice — proof of proposal, not proof of recovery

Sixth vertical slice, picking up exactly where the previous one stopped.
Two competing scopes were weighed before writing any code:

**Option A (chosen) — prompt + parsing + a real provider response
path, with `Healer` still rejecting the result.** `HealingContext` for
`ACTIONABILITY`/`RECEIVES_EVENTS` flows all the way through
`OllamaProvider` to a real, structured `ActionabilityStrategy` —
`ProviderResult.action` is genuinely populated, not stubbed — but
`Healer` continues to reject any non-`SelectorReplacement` action
exactly as it already did (see "HealingAction migration" above). Nothing
in `BasePage.click()`/`fill()` changes.

**Option B (rejected for this slice) — also making `Healer` execute the
strategy** (retry after a wait, click a dismiss target, etc.). Rejected
because it is not "prompt work plus a bit of execution" — it is a
different problem with its own contract questions: `Healer.attempt_heal()`
today returns a bare healed-selector string, which `BasePage` retries
the SAME action against. An `ActionabilityStrategy` doesn't name a new
selector to retry with; it names an action to take before retrying the
ORIGINAL selector (wait N ms, click something else first, or don't
retry at all). `safe_mode.py`'s human-review prompt is written in terms
of "proposed selector." `decision_logger.py` is explicitly
selector-shaped by design, with its own generalization already flagged
as future work once an `ActionabilityStrategy` genuinely reaches it.
Building execution now would mean deciding all of that under the same
commit whose actual goal was proving the LLM could produce a structured
`ActionabilityStrategy` at all — the two questions ("can the model
propose a sound recovery strategy" and "how does PhoenixQA safely carry
it out") are independent and shouldn't be answered by the same slice.

**What this slice proves, stated precisely, same discipline as every
other slice this sprint:** PhoenixQA can collect actionability context,
get a structured, parseable `ActionabilityStrategy` back from a real
provider call, and `Healer` correctly still refuses to act on it. It
does NOT yet prove PhoenixQA can safely recover from a `RECEIVES_EVENTS`
failure — that is Option B, deliberately deferred to its own future
slice, after live verification of this one.

### [Decision] `phoenix/ai/prompts/` package started, `prompt_templates.py` left as-is

`phoenix/ai/prompts/actionability_prompt.py` (new) is the first module
in a package meant to eventually hold one prompt module per category
(`prompts/selector_prompt.py`, `prompts/actionability_prompt.py`) —
but this commit only introduces the package for the NEW path.
`phoenix/ai/prompt_templates.py` (the existing `LOCATOR_RESOLUTION`
prompt) stays exactly where it is; migrating it into
`prompts/selector_prompt.py` is explicitly deferred, not bundled into a
commit whose actual goal is the actionability provider path. Rationale,
stated directly: a working file shouldn't move as a side effect of an
unrelated feature commit — the migration is real future work, tracked
below in TODO, not lost by being left out now. Two small, genuinely
stale docstring references to the long-removed `context.failure_type`
field were fixed in `prompt_templates.py` while it was already open for
this reason — a correction, not the deferred migration itself.

Same reasoning extended to parsing: `phoenix/ai/actionability_response_parser.py`
(new) is a sibling to `phoenix/ai/response_parser.py`, not a second
branch inside it — that file's own docstring already states it "is, and
has only ever been, called from the `FailureCategory.LOCATOR_RESOLUTION`
path." The two parsers duplicate a small (~15 line) JSON-extraction
helper rather than sharing it, deliberately — see "Repo hygiene audit"
above for the project's general stance on reuse-for-its-own-sake; here
the two response shapes (selector + alternatives vs. a five-value
strategy enum + nullable wait/blocker fields) are different enough that
a shared private helper would recreate exactly the kind of coupling
this sprint has spent several slices deliberately removing (`FailureType`
→ `FailureCategory`/`ActionabilityReason`, the router split). If the
extraction logic ever needs to diverge — say, a future reason needs a
different JSON shape entirely — a shared helper would have been a
liability, not a saving.

### [Implementation] `actionability_prompt.py` — a categorically different task from selector replacement

The system prompt is NOT a variant of the selector prompt's "find a new
matching attribute value" — it says outright that the target's selector
is correct and must not change, then walks the model through a genuinely
different decision: given two independently-gathered pieces of evidence
about whatever's blocking the target (Playwright's own call-log naming,
plus `ActionabilityCollector`'s `elementFromPoint()` DOM probe — see the
previous slice), decide whether the blocker looks transient (propose
`wait_and_retry` with a suggested wait), persistent-but-dismissible
(propose `dismiss_blocker`, naming the element), or neither (propose
`no_safe_recovery` at low confidence rather than guessing) — same
"honest low confidence over a plausible-looking guess" principle as the
selector prompt's step 5.

**`force_not_allowed` is deliberately talked out of, not removed from
the enum.** The system prompt explicitly instructs the model never to
propose bypassing Playwright's own actionability check, with the
reasoning spelled out in the prompt itself: a real user's mouse would be
blocked by the same overlay a force-click ignores, so proposing one
would hide a genuine UI problem rather than describe it honestly.
`ActionabilityStrategyKind.FORCE_NOT_ALLOWED` stays in the enum — the
type needs to be able to represent it, and the parser doesn't reject it
if a model disobeys (see next section) — but the prompt actively steers
away from it as a first-class rule, not merely by omission.

`build_user_prompt()` reads from `HealingContext.collector_metadata`,
not `dom_snapshot` — confirmed directly against
`actionability_collector.py`'s actual dict keys
(`target_outer_html`/`target_bounding_box`/
`blocking_element_from_call_log`/`blocking_element_outer_html`/
`blocking_element_bounding_box`/`blocking_element_computed_style`)
rather than assumed, since `dom_snapshot` is explicitly documented as a
short human-readable summary for a log reader, not the shape a prompt
should consume. Handles the case where the DOM probe found nothing
(blocker already gone) by saying so honestly in the prompt text rather
than fabricating a second confirmation — same principle
`ActionabilityCollector` itself already applied when building
`collector_metadata`.

### [Implementation] `actionability_response_parser.py` — parses honestly, does not enforce policy

`parse_actionability_response()` mirrors `response_parser.py`'s three-
part defensive JSON extraction (fenced block → bare `{...}` → first `{`
onward for truncated responses) and its "malformed input becomes a
low-confidence, well-typed result, never a crash" principle — a
hallucinated `strategy` value that isn't a real
`ActionabilityStrategyKind` member falls back to `NO_SAFE_RECOVERY` at
zero confidence via a caught `ValueError`-avoiding membership check
before ever calling the `Enum` constructor, rather than letting an
invalid string reach `ActionabilityStrategyKind(strategy_raw)` and
crash the pipeline.

**Deliberately does NOT reject `force_not_allowed` if the model proposes
it anyway**, despite the prompt instructing against it. The parser's job
is to honestly reflect what the model said, not to enforce the
instruction — and there is currently no live enforcement point to
bypass even if it wanted to: `Healer` rejects every `ActionabilityStrategy`
regardless of which `strategy` value it carries (see the Decision entry
above). If a model disobeys the prompt, that disobedience is itself
useful information sitting in the decision log for whoever eventually
builds the execution layer — silently converting it to
`NO_SAFE_RECOVERY` would erase that signal instead of surfacing it.

`ActionabilityStrategy.reason` is deliberately left `None` by the parser
and filled in by the caller (`OllamaProvider._parse_response()`) from
`HealingContext.actionability_reason` — the model's JSON schema never
asks it to restate which `ActionabilityReason` it was answering for,
since that's already known from the classifier and re-deriving it from
free-form model output would just be a second, less reliable source of
the same fact.

### [Implementation] `OllamaProvider.analyze_failure()` branches on category

`_build_prompt()`/`_parse_response()` route by `HealingContext.category`
(and, for `ACTIONABILITY`, `actionability_reason`), sharing everything
else — the HTTP round-trip, `health_check()`, token/timing bookkeeping —
between both paths. Any category/reason combination neither branch
recognizes raises `NotImplementedError` explicitly, BEFORE any network
call happens (confirmed by a dedicated test asserting `httpx.get`/
`httpx.post` were never called) — this should be structurally
unreachable today, since `ContextCollector`/`ActionabilityCollector`
already refuse to build a `HealingContext` for anything but
`LOCATOR_RESOLUTION` or `ACTIONABILITY`/`RECEIVES_EVENTS`, but the
provider guards explicitly anyway rather than trusting that invariant to
hold forever one layer away.

**No changes to `Healer`, `BasePage`, `safe_mode.py`, or
`decision_logger.py`** — confirmed by running the FULL existing suite,
not just the new tests, and specifically re-reading `test_healer.py`'s
unsupported-action-type tests to confirm they still exercise the same
`isinstance(action, SelectorReplacement)` rejection path unchanged. This
was true by construction (nothing in this slice touches those files) but
verified rather than assumed, same discipline as every other slice.

**Verified: 90/90 full unit suite passes** (70 before this slice + 16
new `parse_actionability_response()` tests, covering every strategy
value, the hallucinated-value and force-not-allowed cases specifically,
and all the same defensive-parsing categories `response_parser.py`
already covers, + 4 new `OllamaProvider` tests — the first unit-level
tests this provider has ever had, since Sprint 3-5 verification for the
selector path was live-run-only. `httpx.get`/`.post` mocked throughout;
no live Ollama call made = 90, confirmed by an actual run). `pyflakes`
run clean across `phoenix/ai/` and `tests/unit/` before commit, per the
hygiene-audit habit established earlier this sprint — caught and removed
one unused `patch` import in the new provider test file.

**Scope, stated explicitly, same as every slice this sprint:** this
proves the LLM can produce a structured `ActionabilityStrategy` for
`RECEIVES_EVENTS` — not that PhoenixQA can safely act on one. `Healer`
still rejects every `ActionabilityStrategy`; `BasePage.click()`/`fill()`
are unchanged; no wait/dismiss/retry execution exists anywhere. **Not
yet verified live** (real browser + real Ollama +
`VITE_POINTER_EVENTS_OVERLAY_ENABLED=true`) — same caveat as the
previous slice's `ActionabilityCollector` work, now extended one layer
further down the pipeline. That live run is the deliberate next step,
before deciding whether to build execution (Option B above) or move on
to a second `ActionabilityReason`.

### [Verification] Live run confirms the full RECEIVES_EVENTS pipeline, end to end

Ran `tests/chaos/test_chaos_login.py::test_successful_login` against a
real Chaos App + real Ollama (`llama3.2`), isolating `RECEIVES_EVENTS`
from every other mechanism per direct discussion: `VITE_CHAOS_LEVEL=HIGH`
with `VITE_OVERRIDE_SELECTOR_ROTATION=false` and
`VITE_OVERRIDE_DOM_MUTATION=false` (leaving only `async_delay` active,
which only affects `AddItemForm` and has no bearing on the login
button), plus `VITE_POINTER_EVENTS_OVERLAY_ENABLED=true`. Confirmed
before this exercise: with `selector_rotation` left active, the hardcoded
`BTN_SUBMIT` selector in `ChaosLoginPage` would never resolve at all —
the failure would classify as `LOCATOR_RESOLUTION`, `Healer` would heal
the selector, `BasePage.click()`'s single un-wrapped retry would then
hit the SAME overlay block a second time, and that second exception
would propagate directly out of `BasePage.click()` without ever
reaching `Healer` again — the `RECEIVES_EVENTS` path would never
actually be exercised. This is exactly why `.env.example`'s own
recommended isolation example (`VITE_OVERRIDE_SELECTOR_ROTATION=false`)
exists — confirmed necessary in practice, not just in theory, before
running anything.

`HEALING_MODE=safe`. Ran with `--log-cli-level=DEBUG` specifically to
get unambiguous proof of the network round-trip, not just a passing/
failing assertion.

**What the run proved, and how each claim is actually supported —
not just "it looked right":**

1. **The failure genuinely classified as `ACTIONABILITY`/`RECEIVES_EVENTS`.**
   Playwright's own call log: `locator resolved to <button.../>` (selector
   correct) followed by 23 retries all reporting
   `<div data-testid="chaos-pointer-events-overlay"></div> intercepts
   pointer events` — the exact signature `parse_playwright_call_log()`
   requires for this classification.
2. **`OllamaProvider._build_prompt()` selected the actionability path,
   not the selector path — proven structurally, not assumed.**
   `_build_prompt()` runs BEFORE `health_check()` in `analyze_failure()`;
   an unrecognized category/reason combination raises
   `NotImplementedError` immediately, before any network call. The debug
   log shows `GET http://localhost:11434/api/tags "HTTP/1.1 200 OK"` DID
   happen — meaning `_build_prompt()` did not raise, meaning it matched
   one of its two known branches. Since the classification (previous
   point) is deterministically `ACTIONABILITY`/`RECEIVES_EVENTS`, the
   only branch it could have matched is the actionability one.
3. **A real LLM response came back and was parsed.**
   `POST http://localhost:11434/api/generate "HTTP/1.1 200 OK"`, followed
   by `[Ollama] Response received (255 chars) in 12907ms` — a real
   round-trip to `llama3.2`, not a mocked or short-circuited one. 255
   chars is consistent with a compact `ActionabilityStrategy` JSON object
   (strategy + confidence + one-sentence reasoning + nullable fields),
   not the longer selector-replacement JSON shape.
4. **`Healer` correctly rejected the result and the ORIGINAL error
   reached pytest**, not a healing-internal exception. The pytest
   traceback shows `base_page.py:83: raise e` — the exact line the
   Sprint 6A bug fix added (see `pages/base_page.py`'s own docstring) —
   re-raising the original `PlaywrightTimeout`, with its full call log
   intact, rather than surfacing `HealingRejectedError`'s own message.

**Observed exactly as predicted, not as a surprise:** no terminal
accept/reject prompt appeared, even in Safe Mode — `Healer` rejects any
non-`SelectorReplacement` action via the `isinstance` check BEFORE
`request_human_review()` is ever called, so there was nothing for a
human to review. `healing_decisions.log` correctly received NO new
entry for this run — the same `isinstance` check exits before
`log_decision()` is reached in both `_attempt_heal_safe()` and
`_attempt_heal_autonomous()`. Both of these were flagged as expected
non-findings before the run, not discovered as surprises during it —
worth recording precisely because a caveat that turns out true on the
first real run is still worth confirming, not just assuming.

**Conclusion, stated at the precision this run actually supports:**
the full pipeline — collect actionability context, build the correct
prompt, get a real structured `ActionabilityStrategy` back from a real
local LLM, and have `Healer` correctly decline to act on it — is now
confirmed working end-to-end against real infrastructure, not just
against mocks. This does NOT confirm the CONTENT of the model's
proposal was good (which strategy it picked, whether the reasoning was
sound) — the raw JSON was never inspected in this run, only its
successful arrival and parsing. Judging proposal quality is a separate
question from proving the pipeline reaches a proposal at all, and was
out of scope for this verification pass.

### Sprint 6B — live ActionabilityStrategy proposal inspection

**[Verification]** Added one permanent `logger.debug()` line in
`OllamaProvider._parse_response()`, scoped strictly to the
`ACTIONABILITY`/`RECEIVES_EVENTS` branch, logging the parsed
`ActionabilityStrategy`'s `strategy`/`confidence`/`suggested_wait_ms`/
`blocking_element`/`reasoning` — mirrors the existing symmetric debug
logging already present for the selector path's HTTP round-trip (same
file), same risk profile (DEBUG level, opt-in via
`--log-cli-level=DEBUG`, nothing printed by default), so kept as a
permanent log line rather than temporary throwaway code removed after
one run. Protected by a new test
(`test_parsed_strategy_is_logged_at_debug_level`, `caplog`-based) rather
than added and left unverified. Re-ran the same live `RECEIVES_EVENTS`
scenario as the previous entry (`HIGH` level, `selector_rotation`/
`dom_mutation` overridden off, `VITE_POINTER_EVENTS_OVERLAY_ENABLED=true`,
`HEALING_MODE=safe`) specifically to capture this line's output — this
is the deliberate next step that entry's own "Conclusion" flagged as
still open.

**[Observed model output]**
- strategy: `wait_and_retry`
- confidence: `0.83`
- suggested_wait_ms: `500`
- blocking_element: `<div data-testid="chaos-pointer-events-overlay" style="position: fixed; top: 0px; left: 0px; width: 100vw; height: 100vh; background: transparent; z-index: 9999;"></div>`
- reasoning: "The blocker is a full-viewport fixed overlay with
  pointer-events enabled, suggesting it's persistent but might be
  transient once dismissed."

**[Assessment]** The proposal was NOT well matched to the actual
collected context, for two independent reasons — not just "a strategy
was picked I'd have picked differently":

1. **`wait_and_retry` is factually wrong for THIS specific overlay.**
   `pointerEventsOverlay.jsx`'s own design (documented above, "a third
   independent Chaos App flag") is explicit: the overlay is present
   *continuously* while the flag is active, "not triggered on a timer or
   a probability roll" — it will never disappear on its own within a
   test's lifetime. A `wait_and_retry` of 500ms, if it had been executed
   (it wasn't — `Healer` still rejects), would have failed identically
   on retry, every time. This is precisely the "wait_and_retry for a
   permanent overlay → the model is guessing" case flagged as a concern
   before this run, now observed rather than hypothesized.
2. **Confidence did not track the uncertainty visible in the model's own
   reasoning.** The reasoning text itself hedges — "persistent BUT MIGHT
   BE transient" — yet the strategy field commits confidently to the
   "transient" interpretation at `confidence=0.83`, not a value that
   reflects that hedge. This is the same pattern already named as Gap
   #11 ("confidence ≠ correctness") for the selector path, now
   empirically observed on the actionability path too, not merely
   assumed to generalize.

**Explicit limitation of this assessment, stated rather than glossed
over:** this is a SINGLE sample (n=1). The debug line added here logs
the PARSED RESULT, not what was actually SENT to the model — the
existing `"Sending healing prompt (N chars)"` log only reports a
character count, not content, so it cannot be independently confirmed
here whether the model was given the target's full `computed_style`
(specifically `pointerEvents: auto`) and misjudged it, or whether the
prompt under-specified what "persistent" evidence should have looked
like. One sample is enough to raise a real, specific concern — not
enough to conclude the prompt is systematically unreliable. `no_safe_recovery`
would likely have been the more defensible answer here (no dismiss
affordance is visible anywhere in `blocking_element`'s HTML), but that
conclusion also rests on one data point.

**[Decision impact]** This does NOT yet support moving to Option B
(`Healer`/`BasePage` executing an `ActionabilityStrategy`). Executing a
`wait_and_retry` that is guaranteed to fail against this exact,
deterministic Chaos App mechanism would not be a neutral no-op — it
would burn a full `suggested_wait_ms` + retry cycle for a heal that
cannot succeed, on every single run, for the one concrete case this
project has actually built and tested. Before Option B is worth
building, PhoenixQA needs either (a) a refined prompt that more
reliably distinguishes "styled to look permanent, no dismiss
affordance" from "might be transient" — a few-shot example built from
THIS exact captured overlay HTML would be a direct, evidence-grounded
next step, not a guess — or (b) a small handful of additional live
samples (same scenario, repeated) to see whether `wait_and_retry` was a
one-off or the model's consistent answer for this overlay shape. Either
of those is cheaper and lower-risk than building execution around a
proposal whose single observed instance would have made things worse,
not better, if acted on.

### Sprint 6B — three more live samples, same scenario: (b) resolved, three new findings (b) alone couldn't have surfaced

Per direct discussion, chose (b) before (a) — gather more samples on the
UNCHANGED prompt before touching it, so any later prompt change has a
real baseline to compare against rather than a guess about what needed
fixing. Ran the identical live scenario (same `.env` config, same
overlay, same target element) three more times, capturing the same
DEBUG log line each time. Combined with the original sample from the
previous entry, this is now **n=4 on an identical input**.

**[Observed model output, all four samples]**

| # | strategy | confidence | blocking_element | reasoning |
|---|---|---|---|---|
| 1 | `wait_and_retry` | 0.83 | populated | "persistent but might be transient once dismissed" |
| 2 | `wait_and_retry` | 0.83 | `None` | "showing no signs of being transient" |
| 3 | `dismiss_blocker` | 0.80 | populated | "fixed position and z-index 9999... persistent and should be dismissed" |
| 4 | `wait_and_retry` | 0.95 | `None` | "might be transient (background transparent). Short wait time may allow the overlay to animate out of sight" |

**[Assessment]** Three findings, each independently significant, none
of which a single sample could have shown:

1. **Genuine non-determinism on an identical input.** 3/4 `wait_and_retry`,
   1/4 `dismiss_blocker`, same 2227-char prompt every time. Root cause
   identified directly in code, not inferred: `ollama_provider.py`'s
   `payload` sends `model`/`prompt`/`system`/`stream` only — no
   `options.temperature` — so every call runs at Ollama's default
   sampling temperature for `llama3.2` (not pinned to 0 / deterministic).
   This matters beyond this one experiment: it means Autonomous Mode
   could make a DIFFERENT decision on the identical failure on different
   runs, which is a real property of the current pipeline, not a
   hypothetical.
2. **Reasoning and strategy directly contradict each other within a
   single response** (sample #2): the reasoning states the blocker shows
   "no signs of being transient," then the strategy field picks
   `wait_and_retry` anyway — a strategy that only makes sense if the
   blocker IS expected to go away. Sample #4 shows a related but distinct
   failure: it invents a causal mechanism with no basis in the provided
   context ("background: transparent" does not imply anything about
   whether an element animates away — those are unrelated CSS
   properties) to justify the same strategy.
3. **Confidence is not merely uncorrelated with reasoning quality — in
   this sample, it runs the WRONG way.** Sample #3, the single most
   internally coherent response (correctly connects `fixed position` +
   `z-index: 9999` to "persistent," and correctly concludes persistent
   things need active handling, not waiting), has the LOWEST confidence
   (0.80) of the four. Sample #4, which fabricates an unsupported causal
   story, has the HIGHEST (0.95). This is Gap #11 ("confidence ≠
   correctness") no longer as a named risk but as a measured, inverted
   correlation on real output.

**Ground truth, unchanged from the previous entry:** `pointerEventsOverlay.jsx`
has no dismiss affordance and is permanently present while active. Given
that, `no_safe_recovery` is the best-supported answer available from the
evidence the collector actually gathers — and it was never proposed, not
once across four samples. `dismiss_blocker` (sample #3) is the closest
call: directionally right that the blocker needs active handling rather
than passive waiting, but there is no actual close control for any
downstream execution to click, so it would fail differently, not
succeed, if ever acted on.

**[Decision impact]** (b) is now answered: `wait_and_retry` was not a
one-off, it is the model's modal (most frequent) answer for this input,
but the SAME input non-deterministically produces internally
contradictory reasoning often enough (2/4 samples) that this reads as a
prompt/sampling problem, not settled model judgment. Two concrete, cheap
fixes are now identified directly from evidence, not guessed at:
- **Pin `options.temperature`** (likely to 0, or near it) in
  `ollama_provider.py`'s request payload — currently unset entirely.
  This alone should remove sampling-driven non-determinism as a
  variable, separating "the prompt reliably produces a bad answer" from
  "the prompt produces a different answer each time" as two different
  problems needing two different fixes.
- **Strengthen the prompt** with an explicit self-consistency
  instruction (reasoning and strategy must not contradict each other)
  and a few-shot example built from THIS exact captured overlay HTML,
  showing `no_safe_recovery` as the correct answer when no dismiss
  affordance is present — grounded in real captured evidence, not an
  invented example.

Recommended order: temperature fix first (cheap, isolates one variable),
THEN re-sample before touching prompt wording — if pinning temperature
alone removes most of the contradiction/confidence-mismatch pattern,
the prompt itself may need less rework than currently appears. Only
after both are tried does re-opening Option B or moving to a second
`ActionabilityReason` become a well-evidenced decision rather than one
resting on a single ambiguous data point.

### [Decision] Pin both `temperature` AND `seed`, not `temperature` alone

Direct follow-up discussion refined the recommendation above before any
code was written. `temperature=0` alone was the initial proposal, but
Ollama's own documented runtime `options` also expose `seed` — set to a
fixed value, it makes generation reproducible for an identical prompt in
a way `temperature=0` alone does not fully guarantee (GPU floating-point
non-associativity can still introduce run-to-run drift even at
`temperature=0`). Adopted `temperature=0` + `seed=42` together, both in
the same `options` object Ollama's `/api/generate` already accepts. `42`
carries no significance beyond being a fixed, memorable constant — any
fixed value produces the same reproducibility property.

**Explicitly reframed, per direct discussion, what this experiment is
actually separating.** Not "is the model good or bad" — two genuinely
different diagnoses, requiring two different fixes:

- **(A) the model samples randomly between good and bad answers** — a
  sampling/temperature problem, fixed by pinning generation
- **(B) the model consistently produces the same, possibly wrong,
  answer** — a prompt/reasoning problem, NOT fixed by pinning generation

Pinning temperature+seed is what makes it possible to tell these apart
on the next re-run: if 3 pinned re-runs now agree with each other, (A)
was the dominant effect and the disagreement seen across the 4 unpinned
samples was sampling noise, not a prompt defect. If pinned re-runs still
produce `wait_and_retry` for this permanent, non-dismissible overlay,
that is now a clean, low-noise signal that the PROMPT needs revision,
not the sampling.

**Decision, stated explicitly for what comes after re-sampling — not
decided yet, deliberately:** even if pinned re-runs consistently produce
`dismiss_blocker` instead, that alone still would not justify moving to
Option B immediately. `dismiss_blocker` is not obviously safe for THIS
overlay specifically, since `pointerEventsOverlay.jsx` has no actual
dismiss control for any execution logic to click — a consistent
`dismiss_blocker` answer would need its own separate follow-up (what
would "dismissing" this particular overlay even mean, mechanically,
if there's nothing to click?) before being treated as a green light,
not just an assumption that "consistent" implies "safe to execute."

### [Implementation] `OLLAMA_TEMPERATURE`/`OLLAMA_SEED` pinned in the shared request payload

Added as module-level constants in `phoenix/ai/ollama_provider.py`,
applied inside `analyze_failure()`'s `payload["options"]` — this is the
ONE payload construction shared by both `LOCATOR_RESOLUTION` and
`ACTIONABILITY` calls (prompt/parser selection branches earlier in the
method via `_build_prompt()`/`_parse_response()`, but the HTTP payload
itself does not), so pinning here affects both paths uniformly rather
than requiring a category-specific carve-out. Deliberate scope choice:
reproducibility is a general provider-quality property, not something
specific to the actionability investigation that surfaced the need for
it — the selector path benefits from the same fix for the same
underlying reason, even though it wasn't the one under investigation.

Two new tests
(`TestOllamaProviderReproducibility::test_locator_resolution_request_pins_temperature_and_seed`
and `::test_receives_events_request_pins_temperature_and_seed`) assert
directly on the sent HTTP payload's `options` dict for both paths,
rather than only documenting the intent in a comment that could
silently drift from the code later.

**Verified: 93/93 full unit suite passes** (91 before this slice + 2 new
reproducibility tests = 93, confirmed by an actual run). `pyflakes`
clean across `phoenix/` and `tests/unit/`.

**Not yet re-verified live** — pinning temperature/seed is committed but
the 3 confirmatory re-runs (per the Decision entry above) have not yet
been executed against real Chaos App + real Ollama. That live re-run is
the immediate next step, before any decision about prompt wording or
Option B.

### [Verification] Confirmatory re-runs resolve A vs B: this is a prompt problem, not a sampling problem

Ran the identical live `RECEIVES_EVENTS` scenario 3 times with
`temperature=0`/`seed=42` now in effect.

**[Observed model output, all three pinned runs — byte-for-byte
identical]**
```
strategy=wait_and_retry
confidence=0.80
suggested_wait_ms=500
blocking_element=None
reasoning="The blocking element is a fixed overlay with pointer-events
enabled, suggesting it's persistent but not transient."
```
Identical down to response length (216 chars every time) and exact
wording — zero variance across three independent HTTP round-trips.

**[Assessment]** Pinning fully eliminated diagnosis (A) — this is not
sampling noise, the three runs prove that directly rather than making
it merely more likely. What's left is diagnosis (B), and this specific
deterministic answer is, if anything, a CLEARER instance of the
reasoning/strategy contradiction than any of the four earlier unpinned
samples: the reasoning states outright "persistent **but not**
transient" — an unambiguous claim that the blocker will NOT go away —
and the strategy field picks `wait_and_retry` anyway, a strategy whose
entire premise is that the blocker WILL go away. This isn't a hedge or
a fabricated causal story (the failure modes seen in the earlier
unpinned samples) — it's the model directly contradicting its own
immediately preceding sentence, consistently, every time.

**[Decision impact]** (A) vs (B) is now resolved with direct evidence,
not inference: this is squarely a prompt problem. The current
`actionability_prompt.py` asks the model to decide "transient vs.
persistent" and separately asks it to pick a strategy, but does not
enforce that the two conclusions actually have to agree — nothing in
the prompt's rules currently catches "I just said persistent, so I must
not choose wait_and_retry." Next step, per the recommended order set
in the previous entries: revise the prompt with (1) an explicit
self-consistency rule connecting the transient/persistent judgment
directly to the allowed strategy choice, and (2) a few-shot example
built from THIS exact captured overlay (`fixed`, `pointer-events:
auto`, `z-index: 9999`, no dismiss affordance) showing `no_safe_recovery`
as the correct answer — grounded in the real, repeatedly-captured
evidence from this investigation, not a hypothetical case.

### [Implementation] `actionability_prompt.py` revised — the original few-shot example was itself teaching the bug

Before writing the revision, re-read the existing `SYSTEM_PROMPT`'s
single `EXAMPLE` closely — and found the likely root cause sitting in
plain sight. That example's blocking element HTML was
`style="position: fixed; z-index: 9999; ..."` with `pointerEvents: auto`,
and its "correct" answer was `dismiss_blocker` with reasoning "shows no
sign of being transient." That styling is nearly identical to the REAL
`pointerEventsOverlay.jsx` this investigation has been testing against
— and the reasoning text is the same "persistent, therefore [wrong
strategy]" shape the live runs kept producing. The example was written
speculatively, before any live overlay had actually been captured, and
it was never revisited once real evidence existed. This doesn't fully
explain the `wait_and_retry` responses (the example itself demonstrated
`dismiss_blocker`, not `wait_and_retry`), but it does show the prompt
was never actually grounded in the real Chaos App mechanism it was
written for — worth naming plainly rather than treated as incidental.

**Three changes made together, not just the two originally scoped:**

1. **Self-consistency instruction added**, as planned — an explicit
   "re-read your own reasoning against your chosen strategy" check,
   naming the exact failure mode observed (reasoning states persistent/
   not transient, strategy picks `wait_and_retry` anyway).
2. **The single example replaced with two, both grounded in real
   evidence, not one — a positive and negative case.** A prompt that
   only ever demonstrates `no_safe_recovery` risks teaching the model to
   default there regardless of context, which would trade one bias for
   another rather than fixing the underlying gap. EXAMPLE 1 is a
   cookie-consent banner WITH a real `<button>` — demonstrating
   `dismiss_blocker` still has a legitimate, correctly-triggered use.
   EXAMPLE 2 uses the ACTUAL `chaos-pointer-events-overlay` HTML this
   project has repeatedly captured, now correctly paired with
   `no_safe_recovery`.
3. **Decision step 3/4 restructured to require finding a SPECIFIC
   interactive dismiss affordance** (a named `<button>`/`<a>`/similar
   with dismiss-suggesting text) before `dismiss_blocker` is allowed at
   all — not just "the blocker looks dismissible" as a vibe. `no_safe_recovery`
   is reframed explicitly as "the correct, confident answer" for a
   persistent blocker with nothing to interact with, not merely a
   fallback for uncertainty (the original prompt only offered it framed
   as the latter, which may itself have discouraged the model from
   reaching for it even when the evidence supported it). The
   `blocking_element` JSON field description now asks for the specific
   dismiss control's HTML, not the whole blocker container, so a future
   execution layer would have something precise to act on rather than
   an entire overlay `<div>`.

**New test file** `tests/unit/test_actionability_prompt.py` (previously
missing entirely — the prompt itself had zero direct test coverage,
only indirect coverage via `test_ollama_provider.py`'s payload
assertions). Protects: the self-consistency instruction's presence, the
corrected `no_safe_recovery` example matching the real overlay HTML
(regression guard against reintroducing the original misleading
`dismiss_blocker` example), the retained positive `dismiss_blocker`
example (guard against overcorrecting to always answer
`no_safe_recovery`), the `blocking_element` field's narrowed
description, and `build_user_prompt()`'s rendering logic (target/blocker
HTML inclusion, honest "DOM probe found nothing" messaging) — previously
only exercised indirectly.

**Verified: 101/101 full unit suite passes** (93 before this slice + 8
new prompt-content/rendering tests = 101, confirmed by an actual run).
`pyflakes` clean.

**Not yet live re-verified.** The next concrete step is re-running the
same live `RECEIVES_EVENTS` scenario with temperature/seed still pinned
(so any change in output is attributable to the prompt, not sampling —
per the recommended order set two entries ago) to see whether the
revised prompt actually produces `no_safe_recovery` (or a correctly-
justified `dismiss_blocker`, if a future overlay variant ever has a real
affordance) instead of the deterministic, self-contradictory
`wait_and_retry` observed three times running on the unrevised prompt.

### [Verification] Live re-runs on the revised prompt: still `wait_and_retry`, but now with FULLY CORRECT reasoning

Ran the live `RECEIVES_EVENTS` scenario 3 times against the revised
prompt, temperature/seed still pinned.

**[Observed model output, all three runs]**
```
strategy=wait_and_retry
confidence=0.80
suggested_wait_ms=300 (runs 1-2) / 300 (run 3, same)
blocking_element=None
reasoning="The blocker is persistent (fixed position with high
z-index) but has no dismiss affordance; waiting for it to potentially
disappear on its own may be the best approach." (runs 1-2, byte-for-byte
identical, 270 chars) / "...may succeed." (run 3, 257 chars — one clause
reworded, everything substantive identical)
```

**[Assessment]** The revised prompt's two explicit teaching goals were
BOTH achieved — the model now correctly names "persistent" AND
"no dismiss affordance," the exact two facts EXAMPLE 2 was built to
teach, and does so far more precisely than any of the four pre-revision
samples (no fabricated causal story, no internal hedge). The
self-consistency instruction, however, still did not hold: the model
states the two facts that the prompt's own decision tree maps directly
to `no_safe_recovery`, and picks `wait_and_retry` anyway, with softened
language ("may be the best approach," "may succeed") that reads as the
model itself signaling low confidence in its own strategy choice while
still assigning it 0.80.

This is a materially different — and more informative — result than
"the prompt didn't work." The prompt fixed the DIAGNOSIS. It did not
fix the DECISION. Those are two separable capabilities, and this is
now direct, repeated (3/3), evidence that a small local model
(`llama3.2`) can reliably fail at the second while succeeding at the
first, even when explicitly instructed, in the same prompt, that the
diagnosis determines the decision.

**[Decision impact]** Further prompt iteration on this specific gap
was judged, per direct discussion, unlikely to be a good use of effort
— the model isn't missing information or misreading evidence anymore;
it is not reliably applying a rule it can state. Decided NOT to keep
tightening prompt wording as the next move. See "[Decision] LLM
proposes, PhoenixQA validates" below for the architectural response
this motivated instead.

### [Decision] LLM proposes, PhoenixQA validates — a deterministic policy guardrail, not more prompt engineering

Direct discussion, following the finding above. Two options were
weighed for how to close this gap for real:

**Option 1 (rejected) — keyword-check the model's `reasoning` text**
(e.g. flag `wait_and_retry` if `reasoning` contains "persistent" or
"not transient"). Rejected as fragile in exactly the way natural
language always is: the same judgment could be phrased a dozen
different ways ("long-lived," "won't disappear," "sticking around," in
English or otherwise), and a keyword-matching validator would be
chasing phrasings indefinitely — itself a small, brittle LLM-output
parser living inside the codebase, the opposite of the deterministic
guarantee this project has tried to build everywhere else (tokenized
selector matching, structured `ClassifiedFailure`, `collector_metadata`
as structured data rather than prose).

**Option 2 (adopted) — validate the proposed strategy against
`collector_metadata`**, the collector's own structured, deterministic
DOM facts, not against anything the model said. The LLM's `reasoning`
field stays purely informational — useful for a human reading a log,
irrelevant to what PhoenixQA actually trusts as evidence. This directly
extends a design principle already used everywhere else in Sprint 6B
(the classifier producing structured `ClassifiedFailure` instead of
string matching on error text downstream; the collector gathering
structured `collector_metadata` instead of only a prose `dom_snapshot`)
to the NEW place this project has never needed it before: the model's
own OUTPUT, not just its input.

**Principle, stated directly, per the discussion that produced it:**
"the LLM may propose. PhoenixQA does not treat that proposal as the
final word — it validates the proposal against hard evidence." This is
a genuinely new architectural layer, not a bigger prompt: previously,
`Healer`'s only defense against a bad `ActionabilityStrategy` was
rejecting the entire type category (still true — nothing executes any
`ActionabilityStrategy` yet). This is the first place in the pipeline
where a SPECIFIC proposal, of a type the architecture is otherwise
prepared to trust, gets checked against ground truth before being
treated as safe to log or reason about further.

**Scope, deliberately narrow:** one rule, for `RECEIVES_EVENTS` only —
`WAIT_AND_RETRY` requires positive evidence, from `collector_metadata`,
that the blocker is actually transient. Not a general-purpose validator
for all five `ActionabilityReason` values (four don't have collectors
yet) or all four `ActionabilityStrategyKind` values (only
`WAIT_AND_RETRY` has an observed, live-confirmed failure mode;
`DISMISS_BLOCKER`'s `blocking_element` could in principle be validated
against the DOM too, but doing so now would be designing a rule with no
observed failure to justify it — see this project's "one vertical slice
at a time" discipline, applied here to policy rules the same way it's
been applied to collectors and prompts all sprint).

### [Implementation] `actionability_policy.py` — and a gap found before it could even be built

Before writing the validator, checked what `collector_metadata` actually
contains today (`ActionabilityCollector`, previous slices):
`position`/`zIndex`/`pointerEvents`/`opacity`/`display`/`visibility` —
NONE of which describes whether something is animating or transitioning.
A "does the evidence support transience" check would have had no real
evidence to check against; every `WAIT_AND_RETRY` proposal would have
been corrected unconditionally, which happens to match this project's
one real captured overlay (genuinely static) but would make the
validator's "positive evidence" branch permanently dead code — not an
honest evidence-based gate, just a disguised unconditional override.

**Fixed by extending `ActionabilityCollector` first**, not by building
the validator around a gap and calling it done. Added `animationName`
and `transitionProperty` to the DOM probe's captured computed style —
two standard CSS properties whose default value (`"none"`) is itself a
real, structural "no evidence" signal, and any other value is real
positive evidence, not an inference from prose. New collector test
(`test_animation_and_transition_style_pass_through_for_policy_validation`)
protects this specific dependency — a regression here would silently
make the policy's evidence check permanently unreachable again.

`phoenix/healing/actionability_policy.py` (new file):
`validate_receives_events_strategy(strategy, context) ->
ActionabilityStrategy`. Returns a NEW object via `dataclasses.replace`
rather than mutating in place, so a caller that already captured the
original proposal (the DEBUG log, see below) keeps an intact record.
Every non-`WAIT_AND_RETRY` strategy value passes through completely
unmodified — confirmed by a parametrized test covering all four other
`ActionabilityStrategyKind` values, including `FORCE_NOT_ALLOWED` (the
prompt already discourages it; this policy deliberately does not ALSO
police it — one rule, for one observed failure, not creeping scope).

`ActionabilityStrategy` (`phoenix/healing/actions.py`) gained three new
fields: `corrected_by_policy: bool`, `original_strategy: Optional[...]`,
`policy_reason: Optional[str]` — populated only by the policy layer,
never by the parser or provider directly, so `corrected_by_policy=False`
unambiguously means "exactly what the model proposed."

**Wired into `OllamaProvider._parse_response()`**, applied AFTER the
existing raw-proposal DEBUG log, not before — the diagnostic log line
added two slices ago must keep showing exactly what the model said,
unmodified, regardless of what the policy does next; the correction
itself gets its own, separate `logger.info()` line
(`"Policy corrected ActionabilityStrategy: wait_and_retry ->
no_safe_recovery (...)"`), so both the original proposal and the
correction are independently visible in a log, not one silently
replacing the other.

**Verified: 113/113 full unit suite passes** (101 before this slice +
10 new `actionability_policy.py` tests + 1 new collector test + 1 new
end-to-end `OllamaProvider` test confirming the correction fires and
both log lines appear = 113, confirmed by an actual run). `pyflakes`
clean across `phoenix/` and `tests/unit/`.

**Not yet live re-verified with this policy layer in place.** The next
concrete step is re-running the same live scenario once more — this
time, `analyze_failure()` should return `NO_SAFE_RECOVERY`
(`corrected_by_policy=True`) even though the model itself still proposes
`wait_and_retry`, since the real captured overlay has never shown
animation/transition evidence in any of the seven live samples gathered
across this investigation so far.

### [Verification] Live re-verification catches a real bug in the policy itself

Also caught, separately: the previous commit's `actionability_policy.py`
had reached GitHub with an EMPTY file (0 bytes) — a save/`git add` race
in the editor, not a content bug. Confirmed via `git show origin/main`
directly rather than trusting the person's local state, fixed by
re-uploading the verified working content, confirmed fixed the same
way (117 lines, both functions present on `origin/main`). Documented
here briefly since it's part of the same verification session, not
because it reflects on the policy's own logic.

Ran the live `RECEIVES_EVENTS` scenario with the (correctly landed)
policy layer in place. Result: `strategy=wait_and_retry` still logged
by the RAW debug line (expected — the model's own proposal, unchanged),
but the expected SECOND log line (`"Policy corrected
ActionabilityStrategy: ..."`) never appeared. The test failed with the
same original `PlaywrightTimeout`, so nothing was broken end-to-end —
but the policy had silently NOT corrected a proposal that should have
been corrected, which is worse than a loud failure: a guardrail that
looks like it's working but silently isn't.

**Root cause, found by checking the CSS specification directly rather
than assuming:** `animation-name`'s initial (default) computed-style
value is `"none"` — but `transition-property`'s initial value is
`"all"`, NOT `"none"`. The original `_has_positive_transient_evidence()`
compared BOTH fields against the same constant (`"none"`). A real
browser's `getComputedStyle()` on a plain, unstyled element — exactly
what `pointerEventsOverlay.jsx` is — reports `transitionProperty: "all"`
by default, which the buggy comparison read as "a transition property
list was explicitly set, therefore positive evidence of transience,"
when it was actually just the ubiquitous browser default present on
nearly every element in existence. This made the "positive evidence"
branch a near-permanent false positive against real browser output,
even though it worked correctly in every unit test — because every
mocked test fixture, written by hand, happened to use `"none"` for both
fields, the one value combination that doesn't trigger the bug.

**This is a case worth naming explicitly, not just fixing quietly:** a
policy specifically built to stop trusting an LLM's free-text reasoning
in favor of "hard," "deterministic" DOM evidence still shipped with an
incorrect assumption about what that hard evidence actually defaults to
in a real browser — caught only by testing against the real thing, not
by unit tests against hand-written mocks. The lesson generalizes past
this one bug: structured, deterministic data is only as trustworthy as
the assumptions encoded in how it gets interpreted, and those
assumptions still need real-world verification, same as anything else
in this pipeline. This is the same category of gap Sprint 2 and Sprint
4's classifier bugs were (a mismatch between assumed and real behavior
found only by running the real thing) — recorded as a pattern this file
has now named at least three times.

**Fixed**: introduced a separate constant per property
(`_NO_ANIMATION_NAME = "none"`, `_DEFAULT_TRANSITION_PROPERTY = "all"`),
with `has_transition` now excluding BOTH `"all"` and `"none"` as
non-evidence. Two things protect this from silently regressing again:
a new regression test using the real captured default (`transitionProperty:
"all"`, not the incorrect `"none"` the original mocks used) named
explicitly for this bug
(`test_regression_default_transition_property_is_all_not_none`), and the
existing "no evidence" test fixture itself corrected to use the real
default rather than the value that happened to hide the bug. The
collector's own pass-through test
(`test_animation_and_transition_style_pass_through_for_policy_validation`)
was also corrected to assert against the realistic `"all"` value rather
than perpetuate the same wrong assumption elsewhere in the test suite.

**Verified: 113/113 full unit suite passes** (112 on `origin/main` before
this fix + 1 new regression test = 113, confirmed via a clean worktree
checkout of `origin/main` rather than assumed from memory). `pyflakes`
clean.

**Not yet re-verified live with the fix in place.** The next concrete
step is, again, the same live scenario — this time genuinely expected
to show both log lines, since the false-positive that suppressed the
correction is now fixed at the source.

### [Verification] Guardrail confirmed working live — both log lines present, closing this slice

Re-ran the identical live `RECEIVES_EVENTS` scenario with the fixed
policy in place.

```
DEBUG ... [Ollama] Parsed ActionabilityStrategy: strategy=wait_and_retry,
confidence=0.80, suggested_wait_ms=500, blocking_element=None,
reasoning='The blocking element is persistent (fixed position with
high z-index) but has no dismiss affordance; waiting for a short
period may allow the overlay to disappear or become less obstructive.'

INFO  ... [Ollama] Policy corrected ActionabilityStrategy:
wait_and_retry -> no_safe_recovery (WAIT_AND_RETRY requires positive
evidence in collector_metadata that the blocker is transient (an
active CSS animation or transition). No such evidence was found...)
```

Both lines present, in the expected order, with the expected content —
the exact shape predicted before this run, not a surprise. The model's
own proposal (`wait_and_retry`, confidence 0.80) is logged first,
completely unmodified — its own hedging language ("may allow... to
disappear") visible in the raw record for anyone reading the log later.
The policy then independently corrects it to `no_safe_recovery`, with
`corrected_by_policy=True` on the object `Healer` would have received
had anything downstream been listening. `Healer` still rejects the
result as an unsupported action type regardless (no execution exists),
so the test still fails with the same original `PlaywrightTimeout` —
unchanged, expected, and itself still correct.

**This closes the loop this investigation opened several entries ago.**
Full chain now confirmed working end-to-end, live, not just in mocks:
overlay blocks a click → `ActionabilityCollector` gathers two
independent blocker signals plus animation/transition evidence →
`actionability_prompt.py` asks the model to decide → `llama3.2`
correctly diagnoses the blocker but proposes an unsafe strategy anyway
→ `actionability_policy.py` catches this deterministically against
`collector_metadata`, not the model's prose → `Healer` still declines
to act on anything in this category → the original Playwright error
reaches pytest untouched. Every arrow in that chain has now been
independently live-verified at least once, several of them (temperature/
seed pinning, prompt revision, the policy itself) verified specifically
BECAUSE an earlier live run surfaced a real problem a mock could not —
`2177d2a` through this entry is a fairly complete record of exactly
that pattern repeating: build a slice, unit-test it, run it for real,
find what only a real run reveals, fix it, verify the fix live too.

**Where this leaves the two questions still open**, restated precisely
now that there's real evidence behind both: (1) Option B (`Healer`/
`BasePage` executing an `ActionabilityStrategy`) remains unbuilt and,
per the "Scope of the actionability provider slice" decision several
entries back, deliberately so — nothing in this investigation argued
FOR building it, several things argued for caution (a small local model
reliably mis-deciding even when correctly diagnosing); (2) a second
`ActionabilityReason` (`VISIBLE`/`ENABLED`/`EDITABLE`) is unblocked and
ready to be picked up as a fresh vertical slice, following the exact
same discipline this one just demonstrated working.

## Sprint 6B — second ActionabilityReason: VISIBLE

### [Decision] `VISIBLE` chosen, with PERMANENT+TRANSIENT as one mechanism, not two

Per direct discussion, weighed against `ENABLED`/`EDITABLE`. `VISIBLE`
won for a reason specific to the RECEIVES_EVENTS investigation: it's
the cleanest way to test the OTHER direction of
`actionability_policy.py`'s guardrail — does it correctly ALLOW
`wait_and_retry` when real evidence supports it, not just correctly
BLOCK it when evidence is absent. Every RECEIVES_EVENTS sample gathered
so far tested only the negative direction (no evidence → correctly
blocked); the positive direction had only ever been unit-tested against
mocks, never observed live.

**Architecturally significant, confirmed by checking the real captured
call log** (`tests/unit/test_failure_classifier.py`): unlike
`RECEIVES_EVENTS`, Playwright's own message for `VISIBLE` is just
"element is not visible" — it names no separate blocking element. All
evidence has to be about the TARGET element's own state, not a second
element. Also notably: the real sample is from a `fill()` action, not
`click()` — VISIBLE naturally fits an input field, not a button, so
`VisibilityDelayWrapper` (the new Chaos App mechanism) targets the
password field in `LoginForm.jsx`, not the login button already
instrumented by `componentRemount`/`pointerEventsOverlay`.

**One mechanism, two modes — PERMANENT and TRANSIENT — deliberately not
two separate Chaos App flags**, per direct discussion: this is the
first mechanism built specifically to generate BOTH ground-truth shapes
(no_safe_recovery and wait_and_retry) from one config knob
(`VITE_VISIBILITY_DELAY_MODE=permanent|transient`), so the collector,
prompt, provider wiring, and policy are all exercised identically
regardless of mode — the only experimental variable is the element's
actual behavior, matching the `dom_mutation` variant pattern from
Sprint 1.

### [Decision] Temporal observation, not CSS declaration — a correction made before this reason's evidence design shipped

Raised in direct discussion, and correct: `RECEIVES_EVENTS`' existing
"positive evidence" check (`animationName`/`transitionProperty`
declared in computed style, from the temperature/seed pinning slice)
is really evidence of ANIMATION CAPABILITY, not evidence that a change
is actually happening or will resolve anything. Concrete
counterexamples that expose the gap: `animation-iteration-count:
infinite` declares an animation that never resolves; `transition-
property: opacity` only says opacity WOULD transition IF it changed,
not that it currently is.

**Resolved for `VISIBLE` by making the evidence temporal, not
declarative**, before the reason's collector/policy/prompt were
finished — not retrofitted after shipping the weaker version.
`ActionabilityCollector` now takes TWO real snapshots of the target's
state (visibility/display/opacity/bounding box), separated by a genuine
wall-clock wait (`page.wait_for_timeout()`, not a JS-side `setTimeout`
inside `evaluate()` — the wait has to happen in real time between two
separate round-trips to the browser, not simulated within one).
`actionability_policy.py`'s `validate_visible_strategy()` checks
whether the state ACTUALLY CHANGED between the two snapshots — an
observed fact — not whether CSS permits a change in theory.

**Deliberately NOT retrofitted onto `RECEIVES_EVENTS` in this same
slice.** One evidence-design change per slice, same discipline this
sprint has applied throughout. `RECEIVES_EVENTS`' weaker,
declaration-based evidence is now an explicitly documented, tracked
limitation (in this file, in `actionability_policy.py`'s own
docstrings, and in `docs/gaps.md` — see below) rather than a silently
accepted gap that happens to have gone unnoticed.

**Known simplification, stated rather than hidden**: a single fixed
observation window (`_VISIBLE_OBSERVATION_WINDOW_MS = 1200`, chosen to
exceed `visibilityDelay.jsx`'s own default 1000ms delay), not the
fuller t0/t1/t2-with-a-ceiling polling design that would catch a wider
range of real-world timing without hardcoding a window length tuned to
this project's own fixture. Tracked as explicit future work in TODO
below, not forgotten scope — the minimum viable version of "observe,
don't declare" was judged sufficient to prove the principle for this
first slice.

### [Implementation] Chaos App: `visibilityDelay.jsx`, fourth independent mechanism

Same pattern as `shadow_dom`/`component_remount`/`pointer_events_overlay`
— independent of `CHAOS_LEVELS`, off by default
(`VITE_VISIBILITY_DELAY_MODE=off`). `VisibilityDelayWrapper` wraps the
password `<input>` in `LoginForm.jsx`, applying `visibility: hidden`
via a cloned element's `style` prop — the wrapped child's own selector,
tag, and DOM position are completely unmodified, only `style` is
merged in, same "don't touch what you're not testing" principle as
every other chaos wrapper in this project.

`TRANSIENT` mode declares a real, genuine
`transitionProperty: 'visibility'` / `transitionDuration` inline from
the moment the element mounts (a real CSS fact, not fabricated to match
what the collector expects), AND drives the actual visibility flip via
a real `setTimeout` — so a live run's two collector snapshots observe
GENUINE behavior, not a scripted illusion of it. `PERMANENT` mode
declares no transition at all, so the browser's own defaults apply
(confirmed in the previous slice: `transitionProperty` defaults to
`"all"`, `animationName` to `"none"`) — though per the temporal-evidence
design above, the policy no longer even reads these CSS fields for
`VISIBLE`, only the observed t0/t1 comparison.

Wired through `chaosConfig.js` (`visibilityDelayMode`/`visibilityDelayMs`
env reading), `App.jsx` (status panel line, prop threading to
`LoginForm`), `.env.example` (documented alongside the existing
`VITE_POINTER_EVENTS_OVERLAY_ENABLED` entry). `npm run build` verified
clean.

### [Implementation] `ActionabilityCollector` extended, `actionability_prompt.py`'s sibling `visible_prompt.py`, `actionability_policy.py` extended

`ActionabilityCollector.collect()` now routes `VISIBLE` to
`_collect_visible_context()` alongside the existing `RECEIVES_EVENTS`
branch. Two `page.evaluate()` calls with a real
`page.wait_for_timeout(_VISIBLE_OBSERVATION_WINDOW_MS)` between them;
`_state_changed()` compares visibility/display/opacity plus
bounding-box width/height across the two snapshots — a width/height
change alone (an expanding accordion, say) counts even if visibility
itself never flips, since that's still a real, observed difference a
future `ActionabilityReason` might need. Missing snapshots (element
disappeared entirely between checks) are treated as "changed" rather
than silently folded into "no evidence."

`phoenix/ai/prompts/visible_prompt.py` (new file, sibling to
`actionability_prompt.py` — same transitional naming debt as before,
not resolved in this commit): system prompt explicitly tells the model
it's being given TWO observations, not a style declaration, and that a
CSS animation/transition property alone does NOT constitute evidence —
teaching the model the same distinction the policy itself now enforces
deterministically. Two examples (no-change → `no_safe_recovery`,
observed-change → `wait_and_retry`), both grounded in the actual
snapshot shape the collector produces. Only two strategy values valid
for this reason (`wait_and_retry`/`no_safe_recovery` — no
`dismiss_blocker`, since there is no separate element to dismiss;
prompt explicitly forbids proposing one, matching the same "don't
invent evidence" principle already established).

`actionability_policy.py`: `_validate_wait_and_retry()` (the shared
RECEIVES_EVENTS/generic-check helper from the previous slice) is now
used ONLY by `validate_receives_events_strategy()`.
`validate_visible_strategy()` is its own, separate implementation
reading `collector_metadata["target_state_changed_during_observation"]`
directly — deliberately not sharing the CSS-declaration-based helper,
per the Decision entry above.

`ollama_provider.py`: `_build_prompt()`/`_parse_response()` extended
with a `VISIBLE` branch under the existing `FailureCategory.ACTIONABILITY`
check. The DEBUG-log-then-policy-correct pattern (previous slice) is
now factored into a shared `_run_actionability_policy()` helper taking
the reason-specific policy function as a parameter, called from both
the `RECEIVES_EVENTS` and `VISIBLE` branches — avoiding duplicating the
same three lines of logging twice, justified now that there's a second
real reason to generalize from (not before).

**Also fixed in passing**: `test_ollama_provider.py` was missing the
end-to-end policy-correction test for `RECEIVES_EVENTS` that an earlier
commit's own message claimed to have added — confirmed genuinely
absent from the file (not just misnamed), most likely lost during the
empty-file incident two commits back. Restored, alongside the new
`VISIBLE` equivalents.

**Verified: 134/134 full unit suite passes** (113 before this slice +
21 new/rewritten tests across `test_actionability_collector.py`,
`test_visible_prompt.py` (new file), `test_actionability_policy.py`,
and `test_ollama_provider.py`, including the restored `RECEIVES_EVENTS`
test = 134, confirmed by an actual run). `pyflakes` clean across
`phoenix/` and `tests/unit/`. `npm run build` clean in `chaos_app/`.

**Not yet live-verified against real Chaos App + Ollama at any point in
this slice** — sandbox tooling could not keep a background dev server
alive across tool invocations for even a browser-only (no-LLM) smoke
test, so this slice ships with unit + build verification only, a
narrower verification base than every previous Sprint 6B slice. Live
verification (both `permanent` and `transient` modes, the actual
generalization test this slice exists to run) is the necessary next
step before this slice can be considered closed the way `RECEIVES_EVENTS`
was.

### [Verification] `VISIBLE`/PERMANENT confirmed live — model correctly self-selects `no_safe_recovery`, no correction needed

Ran the live scenario (`VITE_CHAOS_LEVEL=LOW`, `VITE_OVERRIDE_SELECTOR_ROTATION=false`,
`VITE_VISIBILITY_DELAY_MODE=permanent`, `pointerEventsOverlay` OFF) —
`fill()` on the password field.

```
strategy=no_safe_recovery, confidence=0.80, suggested_wait_ms=None
reasoning="The element's visibility did not change between t0 and t1,
indicating no real action is being taken to make it visible."
```

**Notably different from every `RECEIVES_EVENTS` sample gathered
earlier**: the model reached the correct, policy-compliant answer ON
ITS OWN — no `Policy corrected` log line, because none was needed. The
reasoning explicitly names the temporal evidence
(`"did not change between t0 and t1"`) in the exact vocabulary
`visible_prompt.py` was written to teach, not a vague restatement.
`GET /api/tags` → `POST /api/generate` round-trip confirmed (252 chars,
19453ms). `base_page.py:99: raise e` confirms the original
`PlaywrightTimeout` reached pytest unchanged — first live confirmation
of the `Healing*Error` → original-error path specifically for `fill()`,
not just `click()`.

### [Verification] A wrong first attempt at TRANSIENT reveals a real architectural fact, not a bug

First attempt (`VITE_VISIBILITY_DELAY_MS` left at the default 1000ms,
`pointerEventsOverlay` accidentally still `true` from an earlier
session) produced a passing-looking but WRONG result: the traceback
failed on `click(BTN_SUBMIT)` with `intercepts pointer events` — the
already-verified `RECEIVES_EVENTS` path firing, not `VISIBLE` at all.

**Root cause, worked out from the evidence rather than guessed:**
Playwright's own `fill()` has a built-in actionability retry loop
(default 30000ms) that runs BEFORE ever raising an exception. With
`VITE_VISIBILITY_DELAY_MS=1000`, the password field became visible well
within that 30-second window — Playwright's own polling silently
succeeded and filled it. `PhoenixQA`'s `Healer` was never invoked for
`VISIBLE` at all, because there was no failure to heal. The test then
proceeded to `click(BTN_SUBMIT)`, where the still-enabled
`pointerEventsOverlay` produced a real, but unrelated,
`RECEIVES_EVENTS` failure — an already-fully-verified path from the
previous slice, not a new result.

**This is a genuine architectural fact worth naming, not an edge case
to special-case away**: PhoenixQA's healing pipeline can only ever be
invoked AFTER Playwright's own built-in retry has been fully exhausted.
A `TRANSIENT`-shaped real-world failure that resolves faster than
Playwright's own action timeout will NEVER reach `Healer` — and
arguably shouldn't, since Playwright already recovered on its own with
no help needed. The practical consequence for Chaos App specifically:
`visibilityDelay.jsx`'s default `delayMs` (1000ms) does not, by itself,
exercise the `VISIBLE` healing path for a `fill()` target at all — the
delay has to exceed Playwright's own timeout for `Healer` to ever be
invoked. This mirrors a lesson already learned once before, from a
different angle: Sprint 6A's own note that `VITE_VISIBILITY_DELAY_MS`
(there, for a different mechanism) "must exceed Playwright's internal
30-second retry window" for `Healer` to be invoked at all — now
independently rediscovered here, confirming it as a general property of
this architecture, not a one-off quirk of one mechanism.

### [Verification] `VISIBLE`/TRANSIENT confirmed live — the guardrail's ALLOW direction, working correctly for the first time

Corrected configuration: `pointerEventsOverlay` OFF,
`VITE_VISIBILITY_DELAY_MS=30500` — chosen deliberately to land the
actual reveal just after Playwright's 30000ms `fill()` timeout expires,
so `Healer` is guaranteed to be invoked, and within
`ActionabilityCollector`'s `_VISIBLE_OBSERVATION_WINDOW_MS` (1200ms)
of that expiry, so the collector's second snapshot has a real chance of
catching the change.

```
strategy=wait_and_retry, confidence=0.80, suggested_wait_ms=1200
reasoning="The element's visibility changed from hidden to visible
between t0 and t1, confirming it is becoming actionable."
```

**No `Policy corrected` log line — and for the first time in this
entire investigation, that absence is itself the confirmed-correct
result being tested for**, not merely the default case. Every previous
live sample across both `ActionabilityReason` values had tested the
guardrail's BLOCK direction (no evidence → correctly denied); this is
the first live confirmation of the ALLOW direction (real evidence →
correctly permitted). The model's `reasoning` names the exact observed
change (`"hidden to visible between t0 and t1"`) `visible_prompt.py`'s
positive example was written to elicit, and its `suggested_wait_ms`
(1200) matches the collector's own observation window exactly — a
plausible sign the model is reading the window duration directly out
of the prompt rather than guessing, worth treating as a genuinely good
sign, not over-interpreting from n=1.

**Combined result for this slice, both modes now on record:**

| Mode | Evidence (t0→t1) | Model's own strategy | Policy action | Matches ground truth |
|---|---|---|---|---|
| `permanent` | no change | `no_safe_recovery` (self-selected) | pass through | ✅ |
| `transient` | `hidden`→`visible` | `wait_and_retry` (self-selected) | pass through | ✅ |

Both ground-truth shapes reached the correct final answer WITHOUT the
policy needing to intervene — a materially different outcome from
`RECEIVES_EVENTS`, where the guardrail had to actively correct the
model's proposal in every sample gathered. Tentative, explicitly
n=1-per-mode: temporal, observed evidence may be an easier signal for
`llama3.2` to apply correctly than a CSS declaration was — consistent
with, but not proof of, the `RH-7`-relevant hypothesis that the model's
FAILURE MODE on `RECEIVES_EVENTS` was specifically about connecting a
declared-capability fact to a decision, not about reasoning under
temporal evidence in general. Worth more samples before treating this
as settled — recorded as an observation, not a conclusion, per this
project's own "n=3+ before drawing conclusions" habit (not yet met
here).

**This closes the `VISIBLE` slice's live verification.** Both directions
of `actionability_policy.py`'s guardrail are now confirmed working
against real infrastructure, on two independent `ActionabilityReason`
values, using two different evidence designs (CSS-declaration-based for
`RECEIVES_EVENTS`, temporal-observation-based for `VISIBLE`).

---

## Sprint 8 (pre-coding) — narrow baseline slice (Gap #9), not the full Benchmark Runner

### [Decision] C before B, wide A — verify the LLM is adding value before extending or executing its output

Per direct discussion, following up on the Sprint 6C-D fork left open at
the end of Sprint 6B (build execution of an approved
`ActionabilityStrategy`, vs. a third `ActionabilityReason`): neither.
`RH-1` ("does an LLM outperform a cheap deterministic heuristic?") is
the project's own stated central question and remains fully open —
`ACTIONABILITY` now has real mechanics (two reasons, a policy guardrail,
live verification in both directions) without ever having answered it.
Extending further (`ENABLED`/`EDITABLE`) or investing in execution
(`Healer` acting on an approved `ActionabilityStrategy`) both add cost
to a pipeline whose core premise hasn't been checked yet.

Sequencing decided: **C (baseline) → narrow A (`VISIBLE` execution only)
→ B only if evidence justifies it**, not C → B → A as originally
sketched at the end of Sprint 6B, and not the full A (execute every
approved strategy across every reason) either.

### [Decision] The `RECEIVES_EVENTS`/`VISIBLE` contrast is itself an argument for C, not just a reason to do it eventually

Live evidence already on record (Sprint 6B) points opposite directions
for the two implemented reasons: `RECEIVES_EVENTS` needed
`actionability_policy.py`'s correction on every sample gathered (n=4);
`VISIBLE` self-selected the ground-truth-correct strategy unaided in
both tested modes (n=1 each). Taken together with `ActionabilityReason.VISIBLE`
being the only implemented reason where `ActionabilityCollector` already
gathers a boolean fact (`target_state_changed_during_observation`)
strong enough to *be* the decision rather than merely inform one, this
raises a sharper version of RH-1 for `VISIBLE` specifically: not
"is the LLM somewhat better," but "does the LLM add anything measurable
at all over reading one field `actionability_policy.py` already
computes." Recorded as a hypothesis motivating the design below, not
yet as a finding — no comparison has been run.

### [Decision] Baseline shape is per-`FailureCategory`, not one universal `HeuristicProvider`

The original Gap #9 design (fuzzy/Levenshtein token matching, zero LLM
calls, same `BaseProvider` interface) stays correct for
`LOCATOR_RESOLUTION` — matching a broken selector's tokens against live
DOM attributes is a real algorithm that can be wrong, same shape of
problem the LLM is solving. It is the wrong shape for `ACTIONABILITY`,
where the evidence a "heuristic" would use is not fuzzy at all — it's
the same structured `collector_metadata` `actionability_policy.py`
already reads. Building one `HeuristicProvider` that tries to cover both
would either dumb down the real fuzzy-matching case or overstate what
the actionability case needs. Split into two separate, independently
buildable pieces instead:

1. **`HeuristicProvider`** (`phoenix/ai/heuristic_provider.py`) —
   `LOCATOR_RESOLUTION` only, as originally scoped in Sprint 2's Gap #9
   discussion. Same `BaseProvider` interface, zero LLM calls, fuzzy
   token matching against the live DOM.
2. **`PolicyOnlyProvider`** (name not finalized — candidates:
   `PolicyOnlyProvider`, `DeterministicActionabilityProvider`) —
   `ACTIONABILITY`/`VISIBLE` only. Zero LLM calls; reads
   `HealingContext.collector_metadata` directly and returns
   `wait_and_retry` if `target_state_changed_during_observation` is
   `true`, `no_safe_recovery` otherwise — literally the same rule
   `actionability_policy.py`'s `validate_visible_strategy()` already
   encodes as a correction check, now promoted to be the decision-maker
   itself rather than a guardrail on someone else's decision.
   `RECEIVES_EVENTS` is deliberately excluded from this provider for
   now — its CSS-declaration-based evidence is weaker signal than
   `VISIBLE`'s temporal observation (see the Future work item on
   retrofitting it, tracked below), so a policy-only decision there
   would be a noisier comparison, not a cleaner one.

### [Decision] Comparison scope: enough samples to answer "is there a difference," not a publishable table

Explicitly NOT the full `CHAOS_LEVELS × shadow_dom_enabled` matrix from
the original Sprint 8 Healing Benchmark Runner design (see TODO list,
`README.md`'s Chaos Levels section) — that remains the eventual target
once there's a real reason to believe the comparison is worth running at
that scale. For this slice: `HeuristicProvider` vs. `llama3.2` on a
handful of `LOCATOR_RESOLUTION` live runs (question: does fuzzy matching
already solve most rotation-suffix cases, consistent with the original
Gap #9 framing); `PolicyOnlyProvider` vs. `llama3.2` on the same two
`VISIBLE` ground-truth shapes (`permanent`/`transient`) already exercised
in Sprint 6B. If `PolicyOnlyProvider` matches `llama3.2` on both, that's
a real, reportable finding on its own — not a reason to abandon the
comparison for being "too small," per this project's own established
position (Sprint 2, Gap #9 framing) that a null/negative result is a
finding, not a failure to find one.

### [Implementation] Both baseline providers built — `HeuristicProvider` and `PolicyOnlyProvider`

`phoenix/ai/heuristic_provider.py` (`LOCATOR_RESOLUTION` only): reuses
`locator_resolution_collector.tokenize_selector()` directly rather than
reimplementing rotation-suffix stripping a second time. Fuzzy matching
via stdlib `difflib.SequenceMatcher`, not `python-Levenshtein` — same
class of edit-distance-like signal, zero new dependency; documented as
a deliberate substitution in the module docstring, not a silent
shortcut. Regex-extracts the same five attribute sources
`LocatorResolutionCollector`'s own JS scoring weights
(`data-testid`/`aria-label`/`name`/`placeholder`/`id`; `textContent`
excluded — not a regex-extractable attribute pair, tracked as a known
scope limitation for this baseline, not an oversight).

**A real bug caught by its own test suite before this ever touched
live infrastructure:** the first version combined similarity and
attribute weight multiplicatively (`similarity * weight/max_weight`)
intending weight to break near-ties, exactly like the original
weighted-scoring design this reuses the spirit of. Consequence not
anticipated until a test for it was written: `id` (weight 2 of 5 = 0.4
normalized) could never mathematically clear a 0.5 match threshold
EVEN WITH A PERFECT TEXTUAL MATCH — a low-weight attribute source
silently disqualified good matches instead of merely losing ties.
Fixed by separating the two roles the multiplication had conflated:
similarity alone gates the threshold and IS the returned confidence;
weight only adds a tiny (`0.001`) nudge to the internal ranking score,
just enough to break a genuine tie without ever letting a worse match
outrank a better one. A named regression test
(`test_perfect_match_on_lowest_weighted_attribute_still_passes_threshold`)
protects this specifically — the same "caught by writing the test, not
by using the code" pattern this project has hit repeatedly since
Sprint 2's rotation-suffix regex bug.

`phoenix/ai/policy_only_provider.py` (`ACTIONABILITY`/`VISIBLE` only):
deliberately NOT a smaller LLM — the promotion of
`actionability_policy.py`'s own `validate_visible_strategy()` evidence
rule (`target_state_changed_during_observation` → `WAIT_AND_RETRY`,
else `NO_SAFE_RECOVERY`) to being the decision-maker itself rather than
a correction check on someone else's proposal. Deliberately reuses the
identical metadata key and rule rather than a second implementation
that could drift from the guardrail's own logic over time — flagged as
a small follow-up (extract a shared helper both call) rather than done
now, since duplicating one boolean check isn't worth the churn yet.
`RECEIVES_EVENTS` explicitly excluded — its CSS-declaration-based
evidence is a structurally weaker signal than `VISIBLE`'s observed-fact
evidence, so a policy-only decision there wouldn't be a fair comparison
target for this slice.

Neither provider is wired into `provider_factory.py` — both remain
directly-instantiated experimental controls, per `LEARNINGS.md`
"HeuristicProvider is a control, not a product feature." 16 new unit
tests (`test_heuristic_provider.py`, `test_policy_only_provider.py`),
150/150 full unit suite, pyflakes clean. **Not yet run against the
actual comparison this slice exists for** — both providers exist and
are individually correct, but no script yet runs either one against
real Chaos App mechanisms alongside `llama3.2` to produce an actual
side-by-side result. That comparison is the next concrete step, not
this implementation pass.



### [Implementation] Comparison script built — `scripts/compare_baselines.py`

Standalone tool, not a pytest test, not wired into CI — per the
Sprint 8 "controlled, small-scale" framing, this runs manually against
a live Chaos App + live Ollama and prints/logs a side-by-side result,
rather than being the eventual Sprint 8/9 Benchmark Runner. Triggers
the real Playwright failure directly (not through `BasePage.fill(healing=True)`)
specifically so both the baseline provider and `OllamaProvider` receive
the exact SAME `HealingContext` from one `ContextCollector.collect()`
call — a fairness requirement a naive "run it twice" comparison would
have violated. `locator_resolution`'s correctness is checked live
against the page (`page.locator(selector).count() == 1` — the same
technical-success question `Healer`'s own retry would ask, Option C
framing per Gap #11) since the rotated suffix has no fixed expected
value; `visible_permanent`/`visible_transient`'s correctness is checked
against the two ground-truth shapes already live-verified for the LLM
path in Sprint 6B.

**Not run live during development** — no browser, Chaos App, or Ollama
available in the environment this was written in. Verified as far as
possible without that: `pyflakes` clean, and the script's genuinely
pure logic (the live-correctness check's decision branches, the action
serialization helper, both ground-truth mappings) extracted into
`tests/unit/test_compare_baselines.py` (13 tests, mocked `Page`, no
live browser needed) rather than left completely unverified. This
matters because it caught a real bug before any live run could have:
`baseline_provider` was originally derived from
`type(action).__module__`, which is `"phoenix.healing.actions"` for
BOTH baseline providers (that's simply where the action dataclasses
live) — every logged record would have silently claimed the same
provider regardless of scenario. Fixed with an explicit
`_BASELINE_PROVIDER_NAME` mapping dict, now independently tested. Same
"caught by writing a test, not by running the code" pattern as the
rotation-suffix regex (Sprint 2), the `fill()`/`click()` message-shape
gap (Sprint 4), the hardcoded log mode (Sprint 5), and
`HeuristicProvider`'s weight-as-discount bug earlier in this same
sprint — worth naming again given how often the pattern recurs.

163/163 full unit suite, pyflakes clean. **The actual live comparison
run — pointing this script at a real Chaos App + Ollama and reading
what it prints — has still not happened.** That remains the genuine
next step; everything up to here is tooling and its own correctness,
not a result.



### [Follow-up] Gap #15 (NEW) — three named threats to the Sprint 8 comparison's construct validity

Raised in direct discussion, prompted by the observation that "a large
part of what Chaos App simulates is cheaply solvable without an LLM"
keeps recurring (Sprint 6B's `RECEIVES_EVENTS`/`VISIBLE` contrast, now
the whole premise of Sprint 8) without ever being checked against
whether the EXPERIMENT itself is measuring what it claims to. Three
distinct threats, not one vague caveat:

**Threat 1 — Playwright's own auto-waiting may already be doing most of
the work.** Already on record in this file, just never assembled into
one argument: *"Playwright's built-in action retry silently absorbs
short failures — Healer is never invoked unless the Chaos App delay
exceeds Playwright's timeout window"* and *"Playwright's Locator API
re-resolves on every actionability check"* (the reason `DETACHED_FROM_DOM`
never reproduced in Sprint 6A). Independent, external confirmation: a
sibling project, TestRepairEngine, ran deterministic-only recovery
against this same Chaos App (frozen commit, PhoenixQA's own healer
disabled) and reported *"native Playwright waiting handled the
exercised async delay"* at HIGH with zero healing calls needed at all —
see their README's Sprint 3 section. Consequence: whatever reaches
`Healer`/`ContextCollector` is already a filtered residual — everything
Playwright's own engine could absorb never becomes a sample in this
comparison at all. For `VISIBLE` specifically, this cuts close to the
bone: `ActionabilityCollector`'s `target_state_changed_during_observation`
is an external reconstruction of a fact Playwright's own actionability-
check loop already tracks internally for its own auto-wait. It's
plausible `PolicyOnlyProvider` wins not because the underlying problem
is easy, but because it's recovering information Playwright already had.

**Threat 2 — Chaos App's own realism ranking was never extended to the
two newest mechanisms.** Sprint 1 built a deliberate methodology for
this exact question (DOM Mutation 10/10, Selector Rotation 9/10, Async
Delay 8/10, Shadow DOM 5/10) — but `pointerEventsOverlay.jsx` and
`visibilityDelay.jsx` (Sprint 6B) were never run through it, simply
because they didn't exist yet when that table was written. This is a
concrete, checkable gap, not a vague worry. And there's a specific
reason to expect it matters: `visibilityDelay.jsx` toggles a single
clean `visibility: hidden` on a fixed timer — the purest possible case
of this failure category. Real production visibility failures are
messier (z-index collisions with an asynchronously-loaded cookie
banner, CPU-load-dependent animation duration, occlusion by an
unrelated element rather than true hiding, partial-opacity states) —
exactly the shapes a deterministic rule is LEAST likely to handle well.
Testing the cleanest case first isn't wrong, but a result from it risks
being read as more general than it is.

**Threat 3 — `ActionabilityReason`'s five values are a model of
Playwright's own actionability checks, not a model of production
failures.** They cover exactly what Playwright itself checks before an
action (`visible`/`enabled`/`editable`/`stable`/`receives_events`) —
not, for instance, expired-session-mid-flow, a race between two async
operations, cross-browser rendering differences (this project only
exercises Chromium), or iframe/cross-origin complexity (which
TestRepairEngine's own Sprint 9 treats as a SEPARATE qualification
effort, not a footnote). This project's own history already
demonstrates the list of "what matters in production" isn't
self-evident from the start: the original `DETACHED_FROM_DOM` hypothesis
(from direct Salesforce Lightning experience) was Sprint 2's best guess
at "the most common real failure" and did not reproduce against this
framework's actual interaction pattern in Sprint 6A.

**Consequence, not a blocker:** none of these three threats block
running `scripts/compare_baselines.py` — they define how to READ the
result once it exists. Whatever the comparison shows will be true for
this test-bed, not automatically generalizable to "does an LLM help
with self-healing" as a general claim. Filed as **Gap #15**, explicitly
as an interpretation caveat for Sprint 8's eventual result, not as new
scope to build before that result can be trusted. No resolution
proposed here — a plausible future angle on Threat 1 specifically
(comparing Playwright's default timeout against the actual observation
window each mechanism uses, to quantify how much of "the failure" is
really "waited less than Playwright would have anyway") is noted as a
candidate, not committed to.

### [Verification] First live comparison run — `locator_resolution`, n=3

Ran `python -m scripts.compare_baselines --scenario locator_resolution
--runs 3` against a real Chaos App (`VITE_CHAOS_LEVEL=LOW`, plain
`selector_rotation`, no `dom_mutation`) and real Ollama (`llama3.2`).
First genuinely live result this slice has produced — everything before
this was providers and tooling existing and being individually correct
in isolation, not a result.

**Result: `HeuristicProvider` matched `llama3.2` exactly, 3/3.**

| | `HeuristicProvider` | `llama3.2` |
|---|---|---|
| Correct (live-verified against the page) | 3/3 | 3/3 |
| Confidence | 1.0 every time | 0.95 every time |
| Cost | ~0 (regex + `difflib`) | ~875 input / ~72 output tokens per call |
| Latency | negligible | 15844ms / 5452ms / 5452ms |

For this exact shape of failure — one unambiguous candidate, a rotated
`data-testid`, nothing else in the DOM plausibly matching — the LLM
added no measurable value over the deterministic baseline: same
correctness, lower confidence, real cost, real latency.

**Two caveats, stated now rather than after the fact:**

1. **n=3, and the simplest possible `LOCATOR_RESOLUTION` case.**
   `LOW` + plain `selector_rotation` guarantees exactly one strong
   candidate and a similarity of 1.0 — `HeuristicProvider`'s easiest
   possible input. The real test for this baseline is `MEDIUM`/`HIGH`
   with `dom_mutation` also active, where multiple structurally-similar
   candidates could produce a genuine near-tie the weight-based
   tie-break might resolve differently than an LLM's semantic reasoning
   would. No data on that case yet — this result should NOT be read as
   "the heuristic wins at every difficulty level," only as "it wins on
   the easiest one," which is exactly Gap #15's Threat 2 in miniature:
   the cleanest case of a failure category is the one a deterministic
   rule is best positioned to win on.
2. **Runs 2 and 3 both show `llm_elapsed_ms=5452`** — almost certainly
   coincidence (or some Ollama-side caching effect on an identical
   prompt shape) rather than a real finding, at n=3. Noted, not
   theorized about further at this sample size.

**Not yet run:** `visible_permanent`/`visible_transient` (planned for
the next session) — this entry covers `locator_resolution` only.

### [Verification] Second live comparison run — `visible_permanent`, n=1

Ran `python -m scripts.compare_baselines --scenario visible_permanent
--runs 1` against a real Chaos App and real Ollama (`llama3.2`).

**First attempt failed before producing a comparison at all** —
`PolicyOnlyProvider` raised its own `NotImplementedError` for
`category=FailureCategory.LOCATOR_RESOLUTION`. Root cause: `chaos_app/.env`
still had `VITE_CHAOS_LEVEL=LOW` left over from the `locator_resolution`
run, with `selector_rotation` active and no override — meaning the
FIXED `[data-testid='password']` selector never resolved at all, for
reasons having nothing to do with `visibilityDelay.jsx`.
`parse_playwright_call_log()` correctly classified this as
`LOCATOR_RESOLUTION` (no `"locator resolved to"` marker in Playwright's
message, full stop) — the actionability mechanism never got a chance to
matter. Fixed by explicitly forcing `VITE_OVERRIDE_SELECTOR_ROTATION=false`
and `VITE_OVERRIDE_DOM_MUTATION=false` (the OPPOSITE override state
needed for `locator_resolution`) alongside `VITE_VISIBILITY_DELAY_MODE=permanent`.
Documented as a named environment gotcha in `docs/known-limitations.md`
— exactly the kind of thing that's obvious once found and easy to
re-trip on next time without a written note.

**Second attempt produced a correct comparison result, then crashed on
persistence.** Both providers printed to the terminal correctly:

| | `PolicyOnlyProvider` | `llama3.2` |
|---|---|---|
| Correct | True (`NO_SAFE_RECOVERY`, matching ground truth) | True (`NO_SAFE_RECOVERY`) |
| Confidence | 1.0 | 0.8 |
| Cost | 0 | 1742 in / 69 out tokens |
| Latency | negligible | 11609ms |

But `json.dumps()` then raised `TypeError: Object of type
ActionabilityReason is not JSON serializable` trying to append this
exact (correct) record to `baseline_comparison_results.jsonl` — the
result reached the terminal but was never persisted. Root cause:
`dataclasses.asdict()` converts nested DATACLASSES recursively but does
NOT convert nested Enum fields — `ActionabilityStrategy.reason`/
`.strategy` reached `json.dumps()` as raw `ActionabilityReason`/
`ActionabilityStrategyKind` instances. Fixed with a `_json_default()`
handler (`isinstance(obj, Enum): return obj.value`) passed as
`json.dumps(..., default=_json_default)` — serializes to the same
`.value` string `decision_logger.py`'s own JSON-lines log already uses
for its `failure_type` field, not a repr. Still raises `TypeError` for
anything that ISN'T an Enum, same as `json.dumps()`'s own default
behavior — not a silent catch-all. Three new regression tests
(`test_compare_baselines.py::TestJsonDefault`), 166/166 full suite,
pyflakes clean.

**This same result — `NO_SAFE_RECOVERY` correctly identified by both
providers at zero-vs-nonzero cost — is now the SECOND data point
pointing the same direction as `locator_resolution`'s.** Same caveat
as before applies with equal force here, per Gap #15 Threat 2:
`visible_permanent` is the CLEANEST possible instance of this failure
category (never changes, ever) — the harder question is
`visible_transient`, still pending, where the correct answer requires
recognizing that a change DID happen within the observation window,
not just that nothing changed.

### [Verification] Third live comparison run — `visible_transient`, n=1 — narrow slice complete

Ran `python -m scripts.compare_baselines --scenario visible_transient
--runs 1` (`VITE_VISIBILITY_DELAY_MS=30500`, correctly exceeding
Playwright's own `fill()` default timeout — see `docs/known-limitations.md`
for why this specific number matters). No new issues this run — both
the config gotcha and the JSON serialization bug from the
`visible_permanent` run stayed fixed.

| | `PolicyOnlyProvider` | `llama3.2` |
|---|---|---|
| Correct | True (`WAIT_AND_RETRY`, matching ground truth) | True (`WAIT_AND_RETRY`) |
| `suggested_wait_ms` | 1200 | 1200 (self-reported, matches) |
| Confidence | 1.0 | 0.8 |
| Cost | 0 | 1764 in / 68 out tokens |
| Latency | negligible | 14061ms |

### [Conclusion] Sprint 8's narrow baseline slice — all three planned comparisons done

Consolidated across all three live runs (5 total samples: 3×
`locator_resolution`, 1× `visible_permanent`, 1× `visible_transient`):

**The baseline provider matched `llama3.2` exactly, every single
time, in every scenario tested — 5/5.** In every case, the baseline
also reported HIGHER confidence (1.0 vs. 0.8–0.95) at zero token cost
and negligible latency, against `llama3.2`'s 5.4–15.8s and
~875–1764 input tokens per call.

**What this does and does not show, read against Gap #15 directly —
not as an afterthought:**

- It does NOT show "an LLM adds no value to self-healing." It shows
  that for the SIMPLEST tested instance of `LOCATOR_RESOLUTION`
  (one unambiguous candidate) and the two cleanest possible instances
  of `ACTIONABILITY`/`VISIBLE` (state never changes at all / changes
  exactly once, cleanly, on a fixed timer), a much cheaper
  deterministic rule produces the identical answer.
- `locator_resolution` was tested only at `VITE_CHAOS_LEVEL=LOW` — no
  run yet at `MEDIUM`/`HIGH` with `dom_mutation` active, which is
  where `HeuristicProvider`'s weight-based tie-break could plausibly
  diverge from an LLM's semantic reasoning on a genuine near-tie
  between structurally-similar candidates. This remains completely
  untested.
- `visible_permanent`/`visible_transient` are n=1 each — not n=3+ per
  this project's own established standard (see Sprint 2 "Empirical
  rigor before architecture"). Sufficient to answer "is there
  obviously a difference" (no), not sufficient to rule out variance
  across repeated `llama3.2` sampling the way `RECEIVES_EVENTS`'s n=4
  sampling in Sprint 6B was.

**This is the decision point the Follow-up list has been pointing to.**
Per the original Sprint 8 sequencing (C → narrow A → B only if
evidence justifies extending further), this 5/5 result is a
reasonable basis to move toward narrow `VISIBLE` execution next
(building `Healer` support for an approved `ActionabilityStrategy`,
scoped to `VISIBLE` only) rather than first chasing harder
`LOCATOR_RESOLUTION` cases — but that's a judgment call about how much
more baseline evidence is enough before spending effort on execution,
not something this result settles by itself. Decision for the next
session, not made here.

### [Verification] Fourth live comparison run — `locator_resolution` on `MEDIUM`, n=3

Ran `python -m scripts.compare_baselines --scenario locator_resolution
--runs 3` at `VITE_CHAOS_LEVEL=MEDIUM` (`selector_rotation` +
`dom_mutation`, both explicitly forced on via override rather than
relying on the level default alone — see `docs/known-limitations.md`'s
override gotcha, applied proactively this time instead of re-discovered
the hard way). Motivation, per direct discussion: `LOW`'s n=3 was
explicitly caveated (Gap #15 Threat 2) as the SIMPLEST possible
`LOCATOR_RESOLUTION` case; `MEDIUM` adds `dom_mutation` as the next
cheapest thing to test before deciding what's next for Sprint 8.

**Result: `HeuristicProvider` still matched `llama3.2` exactly, 3/3.**
Combined with `LOW`'s n=3, the baseline now stands at **8/8 total**
across both chaos levels.

**But a real, unrelated finding surfaced along the way — NOT a
`dom_mutation` effect.** Two of three runs showed `HeuristicProvider`
confidence at `0.76`, not the `1.00` seen consistently at `LOW`.
Verified directly: `selectorRotation.js`'s `randomSuffix()`
(`Math.random().toString(36).slice(2, 6)`) occasionally produces a
4-char suffix with NO digits at all (`iuay`, `hrjf` — pure letters).
`tokenize_selector()`'s rotation-suffix regex deliberately requires at
least one digit before treating a suffix as noise (a Sprint 2 decision,
to avoid false-stripping real 4-letter words like "form") — so an
all-letter suffix is NOT stripped, and `SequenceMatcher` then compares
`"username"` against the UNSTRIPPED `"username-iuay"`, landing at
~0.76 instead of a clean 1.0. Confirmed directly:
`tokenize_selector("username-8i8d")` → `["username"]` (has a digit,
stripped) vs. `tokenize_selector("username-iuay")` →
`["username", "iuay"]` (no digit, kept).

This is a property of `selectorRotation.js`'s base36 suffix generator
interacting with `tokenize_selector()`'s existing, deliberate design —
NOT something `MEDIUM`/`dom_mutation` introduced. It could equally have
happened at `LOW`; Sprint 8's original `LOW` n=3 simply got lucky (all
three sampled suffixes happened to contain a digit). Confidence varying
this way did NOT affect correctness in any of these 8 samples — 0.76
still clears `_MIN_SIMILARITY=0.5` — but it's a real, now-documented
source of variance in `HeuristicProvider`'s reported confidence that
wasn't visible in the smaller `LOW` sample. Not treated as a bug: the
underlying regex behavior is a deliberate, already-justified Sprint 2
decision; flagging it here is about `HeuristicProvider`'s confidence
number being noisier than an n=3 sample first suggested, not about
anything being wrong.

No `dom_mutation`-specific effect observed — the landmark-walk step
(`_FIND_LANDMARK_JS`'s `closest('form, section, [role]')`) handled the
wrapped/retagged/unwrapped structure across all three runs without
issue, consistent with the prediction that `dom_mutation` tests
landmark robustness, not candidate ambiguity (see direct discussion:
`dom_mutation` restructures the form's ancestry, it doesn't create new
similarly-named candidate elements — `TicketList`'s three structurally
identical rows remain the more likely place to find a genuine near-tie,
not yet tested; `compare_baselines.py` only targets the login form
today).

`HIGH` deliberately skipped for this scenario — `async_delay` (the only
mechanism `HIGH` adds over `MEDIUM`) only affects `AddItemForm`, never
`LoginForm` (verified: `useChaosDelay`/`async_delay` appears in
`AddItemForm.jsx` only). Running `HIGH` against the login form would be
architecturally identical to `MEDIUM` — no new information, not worth
the run.

### [Decision] `ticket_row_ambiguity` deprioritized — Gap #16 (NEW), moving to Option A next

Investigated before writing any code, per this project's own "vertical
slice sequencing" habit — check the target exists before building
toward it. Two findings, surfaced in this order:

**Finding 1 — `TicketList`'s rows are outside `LocatorResolutionCollector`'s
scan scope entirely.** `_SCORE_CANDIDATES_JS`'s
`document.querySelectorAll('input, button, select, textarea, label, a, [role]')`
does not match a plain `<tr>` (no `role` attribute set in
`TicketList.jsx`). A broken row selector would produce ZERO scoring
candidates — `dom_snapshot` would be the empty-result comment, not a
near-tie. This is a real, previously-undocumented scope boundary of
`LocatorResolutionCollector` in its own right, independent of anything
about baseline comparison — filed as **Gap #16**.

**Finding 2 — even with that scope fixed, `TicketList`'s rotation
design wouldn't produce a genuine near-tie anyway.**
`rotateSelector(`ticket-row-${id}`, ...)` rotates the WHOLE
ticket-specific logical name (`"ticket-row-TCK-001"`), not a shared
base name — so `tokenize_selector()` on each row's post-rotation
`data-testid` yields ticket-ID-specific tokens, not identical ones
across rows. "Structurally identical HTML" (the property `TicketList`
actually has, and the one the Sprint 3 `outerHTML`-collision TODO is
about) is NOT the same property as "tokenwise ambiguous" (what a
near-tie test for `HeuristicProvider` actually needs) — these got
conflated in the original idea from the previous session.

**Decision, per direct discussion: do not pursue further.** Fixing the
scan scope AND redesigning a chaos mechanism to produce genuine
token-level ties would both be real production-code changes, built
solely to serve one comparison test — judged not worth it against
Sprint 8's already-solid 8/8 evidence across two chaos levels. Moving
to **Option A, narrowed** (building `Healer` support for an approved
`ActionabilityStrategy`, scoped to `VISIBLE` only) as the next concrete
piece of work instead. The near-tie question stays open (Gap #16) —
revisit only if a real usage case surfaces one that actually matters,
not as a standalone research detour.

### [Implementation] Option A, narrowed — `Healer` now executes `VISIBLE`'s `WAIT_AND_RETRY`

Built per the D1–D7 decision list from direct discussion (all
confirmed before writing code, matching this project's own "decide,
then implement" habit since Sprint 5's Autonomous Mode design):

- **`attempt_heal()`'s return contract unchanged** (still a bare
  selector string) — `Healer._wait_and_return_original()` calls
  `page.wait_for_timeout(ms)` internally, then hands back the SAME,
  unmodified `broken_selector`. Zero changes to `BasePage.fill()`/
  `click()` — the entire point of keeping the contract minimal (D1).
- **Scope guard is explicit and tested**: only
  `isinstance(action, ActionabilityStrategy) and action.reason ==
  ActionabilityReason.VISIBLE` reaches the new execution path.
  `RECEIVES_EVENTS` — even carrying an identical `WAIT_AND_RETRY`
  strategy — still falls through to the original, unchanged "not yet
  supported" rejection. Protected by a named regression test
  (`test_receives_events_is_completely_unaffected_still_rejected`).
- **`MAX_ACTIONABILITY_WAIT_MS = 5000` / `DEFAULT_ACTIONABILITY_WAIT_MS
  = 1000`** (D3) — a malformed/hallucinated `suggested_wait_ms` cannot
  become an unbounded sleep; Sprint 6B's live ground-truth scenarios
  used `1200ms`, so `5000ms` is a generous but genuinely bounded
  ceiling, not a guess. Both the cap and the missing-value fallback are
  unit-tested directly.
- **`NO_SAFE_RECOVERY` → `HealingRejectedError`** in both modes,
  regardless of confidence — nothing to execute, fits the existing
  exception family exactly (D4).
- **`decision_logger.log_decision()` generalized** (D5): the two
  `SelectorReplacement`-specific fields (`proposed_selector`,
  `alternative_selectors`) now read via `getattr(..., default)`
  instead of direct attribute access — this is precisely the "real,
  future task" flagged (but deliberately not built) back when
  `Healer` first started rejecting `ActionabilityStrategy` outright.
  New fields (`strategy`, `suggested_wait_ms`, `blocking_element`,
  `corrected_by_policy`, `original_strategy`, `policy_reason`)
  surface `ActionabilityStrategy`-specific data — `None` for a
  `SelectorReplacement` entry, populated for an `ActionabilityStrategy`
  one. A human reading a policy-corrected log entry now sees "the
  model said X, policy corrected to Y, because Z" directly, not just
  the final answer.
- **`request_human_review_actionability()`** (D6) — a genuinely
  separate function from `request_human_review()`, not a branch bolted
  onto it, per this project's own "divergence over unification"
  instinct applied to review UX, not just collectors/prompts. Two
  auto-reject paths that never call `input()`: `NO_SAFE_RECOVERY`
  (nothing to wait for) and any `ActionabilityStrategyKind` outside
  the two `VISIBLE` supports (a defensive guard — `visible_prompt.py`
  already restricts the model to these two, but the review function
  doesn't assume that restriction holds upstream). Both auto-reject
  paths are tested against the REAL function body, not a monkeypatched
  stand-in — a regression here would otherwise hide behind
  `test_healer.py`'s own monkeypatching of this same function.
- **`self.policy.min_confidence` reused as-is** for the Autonomous Mode
  gate (D7) — no new policy object, same threshold, same semantics as
  the existing `SelectorReplacement` path.

**Two stale docstrings caught and fixed in the same pass** (same
recurring pattern this project keeps naming): `actions.py`'s module
and `ActionabilityStrategy` class docstrings both still said
"rejected outright... no execution exists yet" — true when originally
written, false as of this implementation.

19 new unit tests across three files (`test_healer.py` +9,
`test_decision_logger.py` +5, `test_safe_mode.py`, a NEW file, +5 —
`request_human_review()` itself has never had direct unit tests, only
Healer-level coverage via monkeypatch; `request_human_review_actionability()`
gets real ones from the start, specifically so its two auto-reject
paths can't regress silently behind a mock). 185/185 full suite,
pyflakes clean.

**Not yet done:** live verification against a real Chaos App +
`visibilityDelay.jsx`. Everything above is correct in isolation
against mocks — the actual `page.wait_for_timeout()` → Playwright
re-attempting the SAME `fill()` → succeeding sequence has not been
observed against a real browser. That remains the next concrete step,
same "unit-tested logic in isolation is not a live result" distinction
this project has drawn consistently since Sprint 4.

### [Verification] `safe_mode.py` corrupted during editing — self-import broke CI, not caught by pyflakes

Caught two ways, in this order: first live (Marcin's own local
`pytest tests/chaos/`), then again independently by GitHub Actions CI
after the fix was shared but not yet committed.

Root cause: an earlier edit to `safe_mode.py` (adding
`request_human_review_actionability()`) went wrong at the file-write
level — the file ended up containing the ENTIRE contents of `healer.py`
appended after the original `request_human_review()`, including
`healer.py`'s own `from phoenix.healing.safe_mode import
request_human_review, request_human_review_actionability` line. At
import time, Python began executing `safe_mode.py`, hit that line
midway through its own not-yet-finished initialization, and tried to
import names from itself that didn't exist yet —
`ImportError: cannot import name 'request_human_review_actionability'
from partially initialized module 'phoenix.healing.safe_mode' (most
likely due to a circular import)`. The `request_human_review_actionability()`
function that was actually intended was never written to the file at
all.

**Why pyflakes never caught this**, worth naming explicitly since it's
a real gap in this project's own quality-gate story: pyflakes performs
static analysis on the AST — it checks for imported-but-unused names
and undefined-but-used names, but it does not EXECUTE imports. A
module importing itself is syntactically valid and, from a pure
name-resolution standpoint at parse time, looks fine — the names being
imported ARE defined later in the same file. The failure only exists
at IMPORT-TIME EXECUTION ORDER, which static analysis doesn't model.
This is the same category of gap as the `dom_snapshot` shape
assumptions — "the tool that's supposed to catch this class of
mistake structurally cannot," not a case of the tool being run
incorrectly.

Confirmed via `python3 -c "from pages.chaos_login_page import
ChaosLoginPage"` — the exact import chain that failed for Marcin —
both before the fix (reproduced the identical error) and after
(succeeded cleanly), not just `pytest --collect-only`, since collection
success can mask import-order subtleties an ad-hoc script exercises
more directly.

**Process gap, not just a code gap:** the fix was verified and shared
as a file for Marcin to test LIVE, and the live test succeeded —
but the fix was never committed. GitHub Actions CI (`.github/workflows/ci.yml`,
which runs `pytest tests/unit/ -m unit` on every push) then caught the
SAME bug independently on the next push, because the broken file was
still what got pushed. Both catches are the SAME root cause, not two
different bugs — recorded together because the sequencing itself is
the lesson: a locally-verified fix that isn't committed is not a fixed
codebase, and CI is exactly the safety net that catches that gap
whether or not a human remembers to ask for the commit.

### [Verification] Live confirmation: `VISIBLE` `WAIT_AND_RETRY` execution works end-to-end — plus a real timing-margin finding

First live run of Sprint 8's Option A (narrowed) implementation,
against `visibilityDelay.jsx` in `transient` mode
(`VITE_VISIBILITY_DELAY_MS=30500`), `HEALING_MODE=autonomous`,
`pytest tests/chaos/ -m chaos -s`. Two tests ran, one field each:

**`test_invalid_credentials` (password field) — PASSED.** `llama3.2`
correctly determined `wait_and_retry` (state changed between t0/t1,
confidence 0.8, `suggested_wait_ms=1200`), `Healer` executed
`page.wait_for_timeout(1200)`, retried `fill()` with the SAME original
selector, and the retry succeeded — **the first live, end-to-end
confirmation of the entire `collect → analyze → execute → retry →
success` chain this slice was built to prove.**

**`test_successful_login` (password field, first test in the session)
— FAILED, but NOT a `Healer` bug.** `llama3.2` determined
`no_safe_recovery` (state did NOT change between t0/t1, confidence
0.8) — `Healer` correctly declined (nothing to execute), `BasePage`
correctly re-raised the ORIGINAL `PlaywrightTimeout` rather than a
healing-specific exception (exactly the documented, intended behavior
— see `healer.py`'s `HealingRejectedError` docstring), and the test
correctly failed to reflect that no fix was found. Every piece of code
did exactly what it was designed to do, given the evidence it received.

**The real finding is in why the EVIDENCE differed between two
back-to-back runs of the identical mechanism** — this is Gap #15
Threat 1 observed live, not theorized. `ActionabilityCollector`'s
observation window is `_VISIBLE_OBSERVATION_WINDOW_MS = 1200`, starting
essentially the moment `Healer` is invoked — i.e., right after
Playwright's own `fill()` timeout (`30000ms` default) expires. With
`VITE_VISIBILITY_DELAY_MS=30500`, the reveal is expected to land
`500ms` into that `1200ms` window. **A `500ms` margin against a
`1200ms` window is not a comfortable margin** — it assumes the gap
between Playwright's timeout firing and the collector's `t0` snapshot
is near-zero, which real system jitter (rendering, GC, OS scheduling)
does not guarantee. `test_successful_login`, running first in a fresh
pytest session, most plausibly had its `t0`/`t1` window land entirely
before the `30500ms` reveal; `test_invalid_credentials`, running
~41 seconds later against an already-warm browser, landed after it.
Same mechanism, same code, different evidence purely from timing
variance around a razor-thin margin — not a flaky test, a
too-tight config value.

**Recommendation, not yet applied:** widen `VITE_VISIBILITY_DELAY_MS`
to something like `32000` (Playwright's `30000ms` + the `1200ms`
observation window + a real buffer) rather than the current `30500`,
which leaves less margin than the observation window itself is wide.
Revisit `docs/known-limitations.md`'s existing note on this env var
once re-tested with the wider margin.

### [Verification] Margin correction — `VITE_VISIBILITY_DELAY_MS=30800` gives consistent 2/2

The `32000` recommendation from the previous entry was wrong, and the
live re-test proved it wrong immediately — both runs got
`no_safe_recovery` again, this time deterministically rather than
intermittently. The error in reasoning: treating the observation
window as "starts at `T`, extends outward, so push the reveal further
past `T` for more margin." The window is actually FIXED-WIDTH,
`[T, T+1200]` — the reveal has to land INSIDE that narrow interval, not
safely after it. `32000ms` pushed the reveal to AFTER the window
closes (`T+1200 ≈ 31200ms`), so the collector could never see a change
— not intermittent bad luck this time, a structural miss every single
run.

Corrected value: `VITE_VISIBILITY_DELAY_MS=30800` — aimed at roughly
the middle of the `[T, T+1200]` window instead of its edge, giving
margin on both sides against jitter in exactly when `T` actually lands.
Re-ran `pytest tests/chaos/ -m chaos -s`: **2/2 passed**, both log
entries showing `strategy: wait_and_retry`, `accepted: true`,
`suggested_wait_ms: 1200`, confidence `0.8` — consistent across both
the "cold" first test and the "warm" second test, unlike `30500`'s
intermittent split. This is the confirmation this slice was building
toward: not just "it worked once," but a config value that produces
the SAME correct result reliably.

**Recorded as the working value** for anyone re-running this scenario:
`VITE_VISIBILITY_DELAY_MS=30800`, not `30500` (too tight against the
window's start) and not `32000` (past the window's end entirely).
`docs/known-limitations.md`'s note on this updated accordingly. The
underlying fragility — a hardcoded `30800` only works because
`_VISIBLE_OBSERVATION_WINDOW_MS=1200` and Playwright's default `fill()`
timeout is `30000ms`; either changing is a silent trap for whoever
edits one without the other — is worth a future hardening pass (e.g.
deriving the recommended delay from the actual constants rather than a
hand-tuned magic number), but not blocking this verification.

### [Verification] `request_human_review_actionability()` confirmed live in a real terminal

First live sighting of the Safe Mode UX built for Option A (narrowed) —
until now, only unit-tested against mocked `input()`. Ran
`pytest tests/chaos/ -m chaos -s` with `HEALING_MODE=safe`,
`VITE_VISIBILITY_DELAY_MS=30800` (the corrected, verified value). Both
tests correctly triggered the review screen; the screen rendered
exactly as designed: page URL, broken selector, the full Playwright
call log, `Actionability: visible`, `Proposed strategy: wait_and_retry`,
`Suggested wait: 1200ms`, `Confidence: 80%`, the model's reasoning, then
the `[y/n]` prompt. Both answered `y` — both tests passed, confirming
the accept path works identically to Autonomous Mode's already-verified
execution, just gated by a human instead of a confidence threshold.

**Small gotcha hit along the way, not a bug:** the first attempt still
ran in `autonomous` mode despite editing `.env` — the file had grown a
second, stray commented-out `# HEALING_MODE=autonomous` line alongside
the live `HEALING_MODE=autonomous` one, and the edit added a new line
rather than changing the existing one. Same category of gotcha this
project has hit before (Sprint 5's `OLLAMA_MODEL` default mismatch,
Sprint 6A's `VITE_COMPONENT_REMOUNT_ENABLED`) — when something "should
have changed" but didn't, check the actual `.env` file content
directly, specifically for duplicate/stray lines, not just whether the
edit was saved.

**Not yet exercised live: the reject path (`n`).** Both prompts were
answered `y` in this run. The reject path's LOGIC is thoroughly
unit-tested (`test_healer.py`'s
`test_safe_mode_rejected_wait_and_retry_never_waits`, plus
`test_safe_mode.py`'s direct `NO_SAFE_RECOVERY`/unsupported-strategy
auto-reject tests) — this is a minor completeness gap in live coverage,
not an unverified code path.

### [Implementation] Execution widened to `RECEIVES_EVENTS` — `WAIT_AND_RETRY`/`NO_SAFE_RECOVERY` only

Decided per direct discussion, after `VISIBLE`'s narrow execution was
live-verified twice (Autonomous and Safe Mode, both consistently). The
scope question investigated first, before any code: `RECEIVES_EVENTS`
allows THREE strategies (`wait_and_retry`, `dismiss_blocker`,
`no_safe_recovery` — one more than `VISIBLE`'s two), and
`actionability_policy.py`'s `validate_receives_events_strategy()` does
NOT validate `dismiss_blocker` against the live DOM at all (only
corrects an unsupported `wait_and_retry` down to `no_safe_recovery`) —
executing `dismiss_blocker` blind would mean parsing a raw, unverified
HTML string from the model and clicking whatever that produced.
Decision: widen to `wait_and_retry`/`no_safe_recovery` only — the exact
same machinery already built and verified for `VISIBLE`, zero new
execution logic — and leave `dismiss_blocker` explicitly rejected,
same as before, deferred to its own future slice once a DOM-validated
guardrail exists for it.

Mechanically small: `healer.py`'s scope check widened from
`action.reason == VISIBLE` to `action.reason in (VISIBLE,
RECEIVES_EVENTS)`; `_execute_visible_strategy_safe/_autonomous` renamed
to `_execute_wait_and_retry_safe/_autonomous` (the internal
`action.strategy != WAIT_AND_RETRY` check inside them already rejected
anything else generically — `dismiss_blocker` needed zero new rejection
logic, just the rename to stop the method name lying about what it now
does). `request_human_review_actionability()`'s scope-limiting checks
were already reason-agnostic (checked `action.strategy`, never
`action.reason`) — needed only docstring/message updates, no logic
changes.

**A real gap caught by a new test, not by using the code:** the
widened scope check originally looked at `action.reason` alone, with
no cross-check against `context.category`. In the real pipeline these
are always consistent — only `ActionabilityCollector` ever sets
`actionability_reason`, only for `ACTIONABILITY` contexts — but nothing
enforced that structurally. A test constructing a deliberately
inconsistent mock (a `LOCATOR_RESOLUTION` context paired with an
`ActionabilityStrategy` claiming `RECEIVES_EVENTS`) executed
successfully instead of being rejected, before `context.category ==
FailureCategory.ACTIONABILITY` was added as an explicit third
condition alongside the `isinstance`/`reason` checks. Same recurring
pattern this project keeps naming across sprints — caught by writing a
test that exercises an edge the "obviously fine" code path never
considered.

Test suite: replaced the now-intentionally-outdated
`test_receives_events_is_completely_unaffected_still_rejected` (which
asserted the OLD, narrower boundary) with four new tests —
`RECEIVES_EVENTS`+`WAIT_AND_RETRY` now executes,
`RECEIVES_EVENTS`+`DISMISS_BLOCKER` still rejected,
`VISIBLE`+`SCROLL_INTO_VIEW` (an unanticipated kind) still rejected,
and the category/reason mismatch cross-check. Old test replaced rather
than silently deleted, so the change in intended behavior is visible in
the test history, not just inferred from a diff. 188/188 full suite,
pyflakes clean.

**Not yet done: live verification for `RECEIVES_EVENTS` specifically.**
`VISIBLE`'s execution is live-verified (twice); this widening reuses
identical machinery but has only been confirmed against mocks so far —
same "unit-tested logic is not a live result" distinction this project
draws every time. Live verification would need
`pointerEventsOverlay.jsx` active and a real overlay scenario where the
model genuinely proposes `wait_and_retry` (e.g. an animated overlay
that disappears on its own) — not yet attempted.

### [Implementation] `pointerEventsOverlay.jsx` gains a TRANSIENT mode — enables live verification of `RECEIVES_EVENTS`' `WAIT_AND_RETRY`

Motivated directly by trying to plan `RECEIVES_EVENTS`' live
verification (the open item from widening `Healer`'s execution scope):
`pointerEventsOverlay.jsx` had only ever been PERMANENT — no timer, no
animation, no way for it to go away — meaning the ONLY ground truth
this mechanism could ever produce was `no_safe_recovery`. Live-testing
the newly-widened `WAIT_AND_RETRY` path for `RECEIVES_EVENTS` was
structurally impossible with the existing mechanism, not just
untried. Per direct discussion ("Fenix to projekt badawczy, dygresji w
nim pełno") — build the mechanism needed rather than settle for
partial verification.

Mirrors `visibilityDelay.jsx`'s `PERMANENT`/`TRANSIENT` split
deliberately, not a new shape: `PointerEventsOverlayMode.TRANSIENT`
declares `transitionProperty: 'opacity'`/`transitionDuration` on the
overlay (the exact evidence `actionability_policy.py`'s
`_has_positive_transient_evidence()` checks — `transitionProperty`
present and not the browser default) while active, then genuinely
UNMOUNTS the overlay (not merely fades it) via a real `setTimeout`
once `delayMs` elapses — a retried click after that point reaches the
button for real, not just in appearance.

**A genuinely easier timing problem than `VISIBLE`'s, confirmed by
re-reading the actual validator code before assuming otherwise:**
`RECEIVES_EVENTS`' evidence is a DECLARED CSS capability, checked in
one snapshot — not `VISIBLE`'s two-snapshot OBSERVED CHANGE across a
narrow, fixed-width window. There's no `[T, T+1200ms]`-style interval
to land inside here. The overlay just needs to have actually
disappeared by the time `Healer`'s retry happens — and that retry
happens well after Playwright's own `click()` timeout (`10000ms`
default) PLUS the LLM round-trip (typically 5-15s) PLUS
`suggested_wait_ms` (~1200ms), i.e. tens of seconds later. A `delayMs`
of `3000-5000ms` has enormous, comfortable margin — nothing like
`VISIBLE`'s `500ms`-out-of-`1200ms` tightrope.

Migration, not an addition alongside the old API: `active: boolean` →
`mode: 'off'|'permanent'|'transient'` + `delayMs`, matching
`visibilityDelay.jsx`'s exact prop shape. `VITE_POINTER_EVENTS_OVERLAY_ENABLED`
→ `VITE_POINTER_EVENTS_OVERLAY_MODE`/`VITE_POINTER_EVENTS_OVERLAY_MS`
threaded through `chaosConfig.js` → `App.jsx` → `LoginForm.jsx`
consistently — a clean rename, not a second parallel flag left
dangling. `chaos_app/.env.example` and `README.md` updated to match;
also caught and fixed a genuinely stale value while touching this
section — `.env.example` still recommended `VITE_VISIBILITY_DELAY_MS=30500`
for `VISIBLE`, the value already proven intermittent and superseded by
`30800` in an earlier entry this same sprint.

**Verified via a real `npm run build`** (Vite, 42 modules), not just
visual inspection — confirmed the new prop name reaches the bundled
output and the old one is completely gone from it (`grep` on the built
JS), rather than trusting that a rename touched every call site by
eye. `dist/`/`node_modules/` cleaned up after, not committed (already
gitignored).

**Not yet done: the actual live pytest run.** This entry is the Chaos
App mechanism existing and building cleanly — the live verification of
`RECEIVES_EVENTS`' `WAIT_AND_RETRY` execution it was built to enable
has not happened yet. That remains the next concrete step.

### [Verification] Live confirmation: `RECEIVES_EVENTS`' `WAIT_AND_RETRY` execution works end-to-end

First live run against the new `pointerEventsOverlay.jsx` TRANSIENT
mode. Took two attempts to get the config right — both informative.

**First attempt — `VITE_POINTER_EVENTS_OVERLAY_MS=3000` — both tests
passed in a suspiciously fast 10.4s total.** Too fast to be real
healing: `click()`'s own timeout alone is `10000ms`, so a single
genuine healing cycle couldn't finish in that time. Root cause,
diagnosed before touching any code: `delayMs` is measured from
component MOUNT (page load), not from the moment `click()` is first
attempted — and `login()` fills two fields before ever clicking. If
navigation + both fills took longer than `3000ms` (plausible on a dev
server), the overlay had already unmounted itself before `click()`
ever started, so the click just succeeded immediately — `Healer` never
engaged at all. A mirror-image mistake to `VISIBLE`'s margin problem
(Gap #15 Threat 1 again, opposite direction): there, the delay was too
LONG relative to when the retry happens; here, too SHORT relative to
when the action first starts.

**Second attempt — `VITE_POINTER_EVENTS_OVERLAY_MS=15000` — 2/2
passed, 54.07s total, timing consistent with genuine healing.**
`healing_decisions.log` confirms exactly what this slice was built to
prove: `"failure_category": "actionability"`,
`"actionability_reason": "receives_events"`, `"strategy":
"wait_and_retry"`, `"accepted": true`, `"mode": "autonomous"`, on both
entries — the first live confirmation of `RECEIVES_EVENTS`' widened
execution path (see "[Implementation] Execution widened to
RECEIVES_EVENTS" above), not just `VISIBLE`'s.

**A minor model-consistency curiosity, not a bug:** the model's own
`reasoning` correctly read the overlay's declared duration —
*"a transition effect suggesting it will disappear after 15
seconds"* — but its `suggested_wait_ms` was only `3000`, inconsistent
with its own stated diagnosis. Didn't matter for this run: by the time
`Healer` even reaches the wait step, `click()`'s own `10000ms` timeout
plus the LLM round-trip (`16187ms`/`8577ms` here) had already consumed
`26187ms`/`18577ms` — well past the overlay's `15000ms` lifetime —
so the additional `3000ms` wait was redundant padding on an
already-resolved situation, not the thing that made the retry work.
Worth remembering as a general caution for reading `suggested_wait_ms`
too literally as "the model's timing judgment was correct" — the
pipeline's own latency did the real work here.

Corrected `chaos_app/.env.example` and `README.md` still needed no
further changes — this confirms the reasoning already written when
`VITE_POINTER_EVENTS_OVERLAY_MS`'s comment was drafted (favor a value
with margin on both sides, `3000-5000ms` suggested as "comfortable" was
itself too low — `15000` is the confirmed working value, closer to
`VISIBLE`'s `30800` in spirit: a value found by testing, not derived
purely from arithmetic in advance). `chaos_app/.env.example`'s comment
range should be corrected in a follow-up doc pass.

This completes Sprint 8 Option A's widening to `RECEIVES_EVENTS`: both
reasons that support `WAIT_AND_RETRY` are now live-verified, not just
unit-tested. `DISMISS_BLOCKER` remains the one deliberately
unaddressed strategy — still proposal-only, by design.

### [Decision + Implementation] Third `ActionabilityReason` — `ENABLED`, built and unit-verified end-to-end

Per direct discussion: `ENABLED` chosen over `EDITABLE` (more common
real-world pattern — a submit button disabled until validation passes
or an async save completes, vs. `EDITABLE`'s rarer readonly-field
case). The classifier already recognized `"element is not enabled"`
(built proactively in Sprint 6B, never used until now) — zero
classifier work needed.

**Key design decision, made before any code:** `ENABLED` mirrors
`VISIBLE`'s evidence model (an observed state change across two real
DOM snapshots), NOT `RECEIVES_EVENTS`' (a declared CSS capability).
"Disabled → enabled" is the same SHAPE of fact as "hidden → visible" —
a boolean-ish DOM property changing over time, not something inferable
from a single static declaration. This determined the shape of every
layer built below.

**Chaos App:** `disabledState.js`, a HOOK (`useDisabledState`), not a
wrapper component — mirrors `asyncDelay.js`'s `useChaosDelay()` shape,
since a disabled state is a plain boolean prop on the SAME button
element, not an extra DOM node. `PERMANENT`/`TRANSIENT` modes built
directly from the start (unlike `pointerEventsOverlay.jsx`, which was
`PERMANENT`-only until Sprint 8 forced a rework) — the pattern is
established now, no reason to under-build a first version. Applied
directly to `LoginForm.jsx`'s existing submit button (`disabled={...}`),
alongside `PointerEventsOverlay` and `ComponentRemountWrapper` already
targeting the same element — independent boolean flags don't
structurally conflict, each test run activates one mechanism at a
time, same as everywhere else in this app. Verified via a real
`npm run build` (43 modules, clean) before touching any Python.

**Collector:** `ActionabilityCollector._collect_enabled_context()`
mirrors `_collect_visible_context()` almost exactly — two snapshots
(`target.disabled`), separated by `_VISIBLE_OBSERVATION_WINDOW_MS`
(REUSED, not a second arbitrary constant for a mechanically identical
wait).

**A real, previously-undiscovered bug caught while writing ENABLED's
mirror of `_state_changed()`, not by using the code:** the ORIGINAL
`VISIBLE` docstring claimed "missing snapshots are treated as changed"
as one blanket rule. The actual code only does that for the ASYMMETRIC
case (found at one point, not the other — `dict != None` → `True`).
When BOTH snapshots are `None` (element never found at either point),
the code has always returned `False` (`None != None` in Python) — which
turns out to be the semantically CORRECT behavior (an element that was
never found at all gives no evidence "waiting longer" would help), not
a bug to fix. The bug was the DOCSTRING overclaiming a single rule for
two genuinely different questions ("did something happen to a real
element" vs. "was there ever anything to observe") — and NEITHER case
had ever been unit-tested for `VISIBLE` before this pass. Fixed: the
docstring now states both cases precisely; four new regression tests
added — two for `VISIBLE` (closing a real, pre-existing coverage gap in
already-shipped, already-live-verified code) and two mirrored for
`ENABLED`. Same recurring "caught by writing a test for something else
entirely" pattern this project keeps naming.

**Prompt:** `enabled_prompt.py`, structurally `visible_prompt.py` with
`disabled` substituted for visibility/display/opacity/bounding-box —
same self-consistency check, same explicit "never propose
`dismiss_blocker`/`force_not_allowed`" rules (this reason has no
separate blocking element either), same two-example shape.

**Policy:** `validate_enabled_strategy()` — a SEPARATE function from
`validate_visible_strategy()`, not a shared call with a parameterized
metadata key, because the POLICY REASON text genuinely differs (naming
"disabled" specifically matters for a human/log reader) even though the
underlying logic is identical. Duplicated logic, not duplicated
meaning.

**Provider wiring:** `OllamaProvider`'s `_build_prompt`/`_parse_response`
dispatch tables gained one more `elif`-shaped branch each, mirroring
`VISIBLE`'s exactly.

**Healer execution widened in the SAME pass, not split into a separate
review cycle:** unlike `RECEIVES_EVENTS` (which needed its own,
deliberately later "Option A, narrowed then widened" decision because
of `DISMISS_BLOCKER`'s unvalidated-guardrail risk), `ENABLED` only ever
produces `WAIT_AND_RETRY`/`NO_SAFE_RECOVERY` — no third, riskier
strategy exists for this reason. Widening `Healer`'s two scope-check
tuples to include `ActionabilityReason.ENABLED` cost one line each; no
reason to defer execution to a future session for a pattern already
proven twice.

**Test suite:** 26 new tests across six files (`test_actionability_collector.py`
+8, including the two `VISIBLE` gap-closing regression tests;
`test_enabled_prompt.py`, a NEW file, +9; `test_actionability_policy.py`
+5; `test_ollama_provider.py` +4; `test_healer.py` +2 net — one existing
`ENABLED`-is-unimplemented parametrized case removed, two new execution
tests added). 214/214 full suite, pyflakes clean.

**Not yet done: live verification.** Everything above is correct
against mocks and a real Vite build — the actual
`page → disabled button → Healer waits → retry succeeds` sequence has
not been observed against a real browser + real Ollama. Same "unit-
tested is not a live result" distinction this project draws every
time. Next concrete step, and likely needs its own timing-margin
discovery pass — `VITE_DISABLED_STATE_MS`'s comment in
`chaos_app/.env.example` deliberately does not suggest a specific
number yet, exactly because both prior timing mechanisms
(`VITE_VISIBILITY_DELAY_MS`, `VITE_POINTER_EVENTS_OVERLAY_MS`) needed a
real live run to find their working value, not arithmetic alone.

### [Verification] Live confirmation: `ENABLED`'s `WAIT_AND_RETRY` execution works end-to-end — a longer margin-finding story than `VISIBLE`/`RECEIVES_EVENTS`

First live run against `disabledState.js` TRANSIENT mode. Took four
config attempts before landing the right value — worth recording the
full sequence, since the WRONG reasoning at each step is as instructive
as the right answer, same spirit as the `VISIBLE`/`RECEIVES_EVENTS`
margin entries before this one.

**Attempt 1 — `VITE_DISABLED_STATE_MS=15000` — both tests failed,
`no_safe_recovery` both times.** Reasoning error: applied
`pointerEventsOverlay.jsx`'s margin logic (sized against TOTAL pipeline
latency including the LLM round-trip) to a mechanism that actually
needed `VISIBLE`'s margin logic (a narrow, fixed observation window).

**Attempt 2 — `VITE_DISABLED_STATE_MS=10800` — same failure.**
Reasoning error: scaled `VISIBLE`'s working value (`30800`, sized
against `fill()`'s `30000ms` default timeout) onto `click()`'s
`10000ms` default timeout (`10000+800`) — correct STRUCTURE, wrong
arithmetic, since `click()`'s timeout and `fill()`'s aren't the only
variables in play.

**Attempt 3 — `VITE_DISABLED_STATE_MS=12000` — same failure again,**
landing between attempts 1 and 2 without resolving anything — three
data points that didn't bracket cleanly, which was itself the signal
that the mental model (not just the arithmetic) was wrong, not merely
imprecise.

**Diagnosis: direct measurement, not more arithmetic on paper.** Added
temporary `console.log`/`print` instrumentation to measure the REAL
mount→click→observation-window→enable timeline. First instrumentation
attempt used `performance.now()` (JS, relative to navigation start) vs.
`time.time()` (Python, Unix epoch) — two different clocks, impossible
to correlate directly. Corrected to `Date.now()` (JS) vs.
`time.time() * 1000` (Python) — both Unix-epoch milliseconds,
directly subtractable. Also added temporary print statements inside
`ActionabilityCollector._collect_enabled_context()` itself to log the
exact t0/t1 collection timestamps, not just infer them.

**What the real measurement showed, confirmed via `React.StrictMode`'s
double-invoke artifact (two `MOUNTED` logs 1ms apart — expected, the
first timer gets cleaned up) and the browser DevTools Console (not the
Elements panel — a real mix-up along the way, worth naming since it
wasted a round-trip):** `click()` starts only ~136ms after mount (both
`fill()`s are near-instant with rotation off) — NOT the ~2000ms this
project's own earlier margin reasoning assumed. The observation window
opens at `~10649ms` (click()'s `10000ms` timeout + `~513ms` collector
overhead) and closes at `~11866ms` (`+1200ms` window) — `~1217ms` wide,
matching `_VISIBLE_OBSERVATION_WINDOW_MS=1200` almost exactly. All
three failed attempts (`15000`, `10800`, `12000`) landed OUTSIDE this
specific, narrow, measured interval — not because the underlying
PATTERN (window-based margin, not total-latency margin) was wrong, but
because every value was arithmetic on an incorrect assumption about
when `click()` actually starts.

**Working value, confirmed 2/2: `VITE_DISABLED_STATE_MS=11200`** —
aimed at the middle of the measured `[10649, 11866]` window with margin
on both sides. `healing_decisions.log`/diagnostic trace confirmed:
`t0: disabled=True`, `ENABLING` inside the window, `t1: disabled=False`
— the model correctly read the real change, `Healer` executed
`wait_and_retry`, both tests passed.

**Process note, stated plainly:** three wrong config values in a row,
corrected only by measuring instead of continuing to reason from an
unverified mental model, is exactly the discipline this project's own
`LEARNINGS.md` has argued for since Sprint 2 — and a useful reminder
that even having successfully found two prior margins (`VISIBLE`,
`RECEIVES_EVENTS`) doesn't make the THIRD one derivable by pattern-
matching the first two; each mechanism's actual timing has to be
checked, not assumed from the shape of a previous success.

### [Implementation] "Mały porządek" — timing constants named, and a real bug found while doing it

Started as a documentation-only cleanup (point the three chaos
mechanism `.env.example` comments at real named config instead of
vague "Playwright's own default" language) — turned into a real code
fix once the derivation was checked closely rather than assumed.

**Real bug found: `fill()` never actually used `HEALING_TIMEOUT` at
all.** `BasePage.fill()` called `.fill(value)` with no `timeout`
argument — silently relying on Playwright's own internal default
(`30000ms`) instead of `self.settings.healing_timeout`. `click()`, by
contrast, has always correctly passed `timeout=self.timeout`
(`settings.default_timeout`) explicitly. `HEALING_TIMEOUT=30000` sat in
`config/settings.py` and every `.env`/`.env.example` since the
project's start, doing nothing — its value happened to numerically
match Playwright's unrelated default, which is exactly why this went
unnoticed for this long: `fill()`'s real-world behavior never visibly
changed, so nothing ever prompted checking whether the setting was
wired up. Caught only because this cleanup pass required naming WHICH
config value each chaos mechanism's margin actually depends on — doing
that precisely meant re-reading `fill()` closely enough to notice the
asymmetry with `click()`.

**Fixed:** `BasePage.__init__` gains `self.healing_timeout =
settings.healing_timeout`; both `fill()` call sites (original attempt
and retry-after-heal) now pass `timeout=self.healing_timeout`
explicitly, mirroring `click()`'s existing pattern. `HEALING_TIMEOUT`
is now a real, load-bearing setting, not a documented-but-ignored one.
No behavior change at the current default (`30000` either way) — but
anyone who changes `HEALING_TIMEOUT` in their own `.env` will now see
`fill()` actually respond to it, instead of silently continuing to use
Playwright's `30000ms` regardless.

**A second, smaller gap found and closed in the same pass:**
`fill()`'s retry-after-heal path had never had a "successful heal"
test — `click()`'s equivalent test class has one, `fill()`'s didn't.
Added, mirroring `click()`'s version, and incidentally confirms the
`healing_timeout` fix reaches BOTH `fill()` call sites, not just the
one the rejection test already covered.

**Also removed:** a genuinely unused `from config.settings import
Settings` in `pages/chaos_login_page.py`, caught by pyflakes during
this same verification pass (never used directly in that file — only
as a type hint in the parent `BasePage` class).

**Documentation, the originally-intended scope:** all three chaos
mechanism margin comments (`VITE_POINTER_EVENTS_OVERLAY_MS`,
`VITE_VISIBILITY_DELAY_MS`, `VITE_DISABLED_STATE_MS`) now name
`DEFAULT_TIMEOUT`/`HEALING_TIMEOUT` explicitly instead of saying
"Playwright's own default" — and root `.env.example`'s own comments on
those two variables now point back at which chaos mechanisms depend on
them, closing the loop in both directions. Also fixed a genuine
regression from the previous commit: `VITE_DISABLED_STATE_MS`'s
comment still said "Not yet live-tested" despite that same commit's
message claiming it was updated — the live-verification commit's own
`.env.example` edit apparently didn't land as described. Caught by
re-reading the file fresh after a clean clone rather than trusting the
previous commit message's own account of what it changed.

**Explicitly NOT touched:** none of the three confirmed working margin
values (`15000`, `30800`, `11200`) changed. This pass is about making
their DERIVATION traceable to real config, not about re-deriving or
second-guessing values already confirmed live, 2/2, in each case.

5 new/changed test assertions (1 updated, 1 new) in
`test_base_page.py`. 215/215 full suite, pyflakes clean (including a
real, newly-surfaced warning in `chaos_login_page.py`, also fixed).

### [Implementation] Baseline comparison widened to `ENABLED` — closing a real gap in Sprint 8's own research loop

Decided per direct discussion: with three `ActionabilityReason` values
now fully live-verified (`VISIBLE`, `RECEIVES_EVENTS`, `ENABLED`), the
Sprint 8 baseline comparison (`PolicyOnlyProvider`,
`scripts/compare_baselines.py`) had only ever been run against
`VISIBLE` — a real, previously-unaddressed gap in the project's own
stated RH-1 research loop, not a cosmetic one. Chosen over `EDITABLE`
(a fourth reason) or `DISMISS_BLOCKER`'s execution risk (a harder,
separate design problem) because it directly closes a loop the project
had already opened rather than opening a new one.

**Why this was cheap, not a new design:** `validate_enabled_strategy()`
was deliberately built (prior session) to reuse `VISIBLE`'s evidence
model exactly — same `target_state_changed_during_observation` metadata
key, same rule. `PolicyOnlyProvider` therefore needed only two changes:
widen the scope-check set from `{VISIBLE}` to `{VISIBLE, ENABLED}`, and
replace a hardcoded `reason=ActionabilityReason.VISIBLE` in both return
branches with `reason=context.actionability_reason`.

**A real, previously-latent bug the hardcoded `reason` would have
produced had this widening not fixed it:** before this change, if
`PolicyOnlyProvider` had ever been called with an `ENABLED` context
(it never was, since the scope check rejected anything but `VISIBLE`),
its returned `ActionabilityStrategy` would have silently CLAIMED
`reason=VISIBLE` regardless of what it was actually asked to analyze —
the exact same category of bug already caught once this sprint
(`baseline_provider` field derived from a method that couldn't
distinguish providers). Guarded now by a dedicated regression test
(`test_returned_action_reports_enabled_not_hardcoded_visible`) plus its
mirror in the other direction (`test_visible_context_still_reports_visible_not_enabled`)
— confirming the widening didn't silently break the reason it already
worked for.

**`scripts/compare_baselines.py` widened in parallel:** two new
scenarios, `enabled_permanent`/`enabled_transient`, mirroring
`visible_permanent`/`visible_transient`'s naming and ground-truth
pattern exactly. One real difference needed, not just copy-paste:
`ENABLED`'s chaos mechanism (`disabledState.js`) lives on the login
BUTTON, not a form field — `_trigger_failure()` needed a genuine branch
for `click()` vs. `fill()`, including filling both form fields first
(fast, no healing needed) to match the real `login()` flow this
scenario was live-verified against, not an artificially isolated
button click. `_run_once()`'s own dispatch logic needed ZERO changes —
its existing `if scenario == "locator_resolution": ... else:` branch
already routes any non-`locator_resolution` scenario through
`PolicyOnlyProvider()`, which now correctly handles `ENABLED` contexts
itself.

10 new unit tests (4 `PolicyOnlyProvider`, 6 `compare_baselines.py`).
224/224 full suite, pyflakes clean.

**Not yet done: actually running the comparison.** The tooling is
built and unit-verified — nobody has yet pointed
`scripts/compare_baselines.py --scenario enabled_permanent`/
`enabled_transient` at a real Chaos App + Ollama to see whether
`PolicyOnlyProvider` matches `llama3.2` for `ENABLED` the way it
already does for `VISIBLE` (5/5 on `VISIBLE`+`locator_resolution`,
confirmed earlier this sprint). That result is the actual point of
this slice — everything here is the instrument, not the finding.

### [Follow-up] Remaining next steps

























- ~~Implement `HeuristicProvider` for `LOCATOR_RESOLUTION`~~ — DONE, see
  [Implementation] above
- ~~Implement `PolicyOnlyProvider` for `ACTIONABILITY`/`VISIBLE`~~ —
  DONE, see [Implementation] above
- ~~Build a comparison script~~ — DONE, see `scripts/compare_baselines.py`
  and the [Implementation] entry above
- ~~Actually RUN `scripts/compare_baselines.py` for all three
  scenarios~~ — ALL THREE DONE (see [Verification]/[Conclusion] entries
  above): `locator_resolution` n=3, `visible_permanent` n=1,
  `visible_transient` n=1 — baseline matched `llama3.2` 5/5, always at
  higher confidence, zero cost, and negligible latency vs. `llama3.2`'s
  real token cost and 5.4–15.8s per call. Narrow slice complete
- ~~Test `locator_resolution` at `MEDIUM` (`dom_mutation` active)~~ —
  DONE, see [Verification] "Fourth live comparison run" above: still
  3/3, baseline now 8/8 total. `dom_mutation` did not surface a
  near-tie (confirmed it tests landmark-walk robustness, not candidate
  ambiguity, as predicted in direct discussion) — but the run
  incidentally surfaced a real, unrelated finding about
  `HeuristicProvider`'s confidence varying with `selectorRotation.js`'s
  suffix randomness (see that entry). `HIGH` skipped as redundant —
  `async_delay` never touches `LoginForm`
- ~~New candidate for a genuine near-tie test: `TicketList`'s rows~~ —
  INVESTIGATED, DEPRIORITIZED (Gap #16). Two blockers found: rows are
  outside `LocatorResolutionCollector`'s scan scope entirely (`<tr>`
  doesn't match `input, button, select, textarea, label, a, [role]`),
  AND even with scope fixed, the rotation design wouldn't produce a
  genuine tokenwise tie (each row's rotated name is ticket-ID-specific,
  not shared). Not pursued further — would require production-code
  changes solely to serve one comparison test. See [Decision]
  `ticket_row_ambiguity` deprioritized" above
- ~~Decided: moving to Option A, narrowed~~ — DESIGNED (D1–D7,
  confirmed via direct discussion) AND IMPLEMENTED. `Healer` now
  executes `VISIBLE`'s `WAIT_AND_RETRY` (waits, then retries with the
  SAME original selector — no new selector, no `BasePage` changes) and
  correctly declines `NO_SAFE_RECOVERY`/low-confidence in both Safe and
  Autonomous Mode. `RECEIVES_EVENTS` deliberately untouched, still
  proposal-only. 19 new unit tests, 185/185 full suite. See
  [Implementation] "Option A, narrowed" above
- ~~Not yet done: live verification~~ — DONE. `WAIT_AND_RETRY` confirmed
  working end-to-end (`page.wait_for_timeout()` → retry with the SAME
  selector → success, test passed). Also caught and fixed a
  file-corruption bug in `safe_mode.py` (self-import, broke CI) along
  the way — see [Verification] entries above.
- ~~Widen `VITE_VISIBILITY_DELAY_MS` and re-test~~ — DONE, but the
  first attempt (`32000`) was based on WRONG reasoning (treated the
  observation window as open-ended rather than fixed-width) and made
  things WORSE (0/2, deterministically missed). Corrected to `30800`
  (middle of the `[T, T+1200]` window, not past its edge) — re-tested,
  **2/2 passed consistently**. This slice is now genuinely done: not
  just "worked once" but a config value that reliably reproduces the
  correct result. See [Verification] "Margin correction" above
- ~~Test Safe Mode UX live~~ — DONE.
  `request_human_review_actionability()` confirmed rendering correctly
  in a real terminal (page URL, error, strategy, wait time, confidence,
  reasoning, `[y/n]` prompt) and the accept path works identically to
  Autonomous Mode's execution. **Reject path (`n`) still not exercised
  live** — logic is thoroughly unit-tested, this is a minor live-coverage
  gap, not an open question about correctness. See [Verification]
  "confirmed live in a real terminal" above
- ~~Extend execution to `RECEIVES_EVENTS`~~ — DONE, narrowed to
  `WAIT_AND_RETRY`/`NO_SAFE_RECOVERY` (`DISMISS_BLOCKER` deliberately
  still excluded — no DOM-validated guardrail exists for it yet).
  Caught a real cross-check gap via a new test (`action.reason` alone
  wasn't cross-checked against `context.category`) — now fixed and
  tested. 188/188 full suite. **Not yet live-verified for
  `RECEIVES_EVENTS` specifically** — reuses `VISIBLE`'s already-verified
  machinery unchanged, but only confirmed against mocks so far. See
  [Implementation] "Execution widened to RECEIVES_EVENTS" above
- ~~Build a TRANSIENT variant of `pointerEventsOverlay.jsx`~~ — DONE.
  `PointerEventsOverlayMode.TRANSIENT` mirrors `visibilityDelay.jsx`'s
  pattern, unmounts the overlay for real after `delayMs`, declares
  real `transitionProperty` evidence while active. Migration, not an
  addition: `active: boolean` → `mode`/`delayMs` threaded consistently
  through `chaosConfig.js`/`App.jsx`/`LoginForm.jsx`. Verified via a
  real `npm run build` (42 modules, clean), not just inspection. Also
  fixed a stale `30500` recommendation for `VITE_VISIBILITY_DELAY_MS`
  in `chaos_app/.env.example`, missed in an earlier doc-only pass.
  **The actual live pytest run this mechanism was built to enable —
  not yet done.** See [Implementation] "pointerEventsOverlay.jsx gains
  a TRANSIENT mode" above
- ~~The actual live pytest run~~ — DONE, 2/2 passed. Took two attempts:
  `VITE_POINTER_EVENTS_OVERLAY_MS=3000` was too short (overlay
  vanished before `click()` was even first attempted, `Healer` never
  engaged); `15000` gave margin on both sides and confirmed
  `RECEIVES_EVENTS`' `WAIT_AND_RETRY` execution end-to-end
  (`healing_decisions.log`: `strategy: wait_and_retry`,
  `accepted: true`, `mode: autonomous`, both entries). Sprint 8 Option
  A's widening to `RECEIVES_EVENTS` is now genuinely complete — both
  reasons live-verified, not just `VISIBLE`. See [Verification] "Live
  confirmation: RECEIVES_EVENTS' WAIT_AND_RETRY execution" above

---

## TODO (future sprints)
- Future sprint (not yet assigned): decide whether is_visible()/get_text() should support healing=True at all, and what "healing" means for a boolean-returning assertion vs an action — surfaced by test_invalid_credentials failing on MSG_ERROR despite successful click/fill healing elsewhere in the same test
- Sprint 1: implement CHAOS_LEVELS as dict (LOW/MEDIUM/HIGH, level → mechanism list), not count-based
- Sprint 1: shadow_dom is an independent flag (SHADOW_DOM_ENABLED), not part of CHAOS_LEVELS — combinable with any level
- Sprint 1: dom_mutation.py gets most internal variants (wrap/retag/nest/reorder) — highest realism mechanism
- Sprint 1: implement `get_mechanisms_for_level()` helper — returns level's mechanism list only; shadow_dom checked separately
- Sprint 1: parametrize chaos tests by `chaos_level` AND `shadow_dom_enabled` from the start — avoids rewriting tests in Sprint 7
- Sprint 2: implement FailureType classification (classify_playwright_error) as the entry point to Context Collector — even though only SELECTOR_NOT_FOUND gets a full strategy this sprint, the routing structure must exist now
- Sprint 2: implement weighted semantic scoring (tokenize broken_selector, score DOM elements by data-testid/aria-label/name/placeholder/id/textContent with weights 5/4/4/3/2/1), THEN closest(form/section) from best candidate, THEN shadow DOM check — not naive "first visible landmark"
- Sprint 3: replace outerHTML re-matching with stored ElementHandle / unique ancestor path — identical elements currently collide
- Sprint 3 or its own sprint (REQUIRED, not optional): implement DETACHED_FROM_DOM context-gathering strategy — most common real-world Salesforce/Lightning-style failure per hands-on experience. **Update (Sprint 6A): deprioritized after a controlled experiment found no reproduction against this project's Locator-based interaction pattern across 4 escalating attempts — see "Sprint 6A conclusion" above. Not proven impossible, not resolved — superseded in priority by the NOT_VISIBLE/TIMEOUT_WAITING TODO below.**
- Sprint 3 or its own sprint (REQUIRED, not optional): implement NOT_VISIBLE and TIMEOUT_WAITING strategies
- Future: Chaos App needs a new mechanism simulating component remount / detach-mid-action to actually test DETACHED_FROM_DOM handling — doesn't exist yet in current 4 mechanisms. **Update (Sprint 6A): built (`componentRemount.jsx`) and tested across 4 escalating configurations — did not reproduce the target failure against this project's Locator-based interactions. See "Sprint 6A conclusion" above.**
- Before Sprint 6: resolve "healing correctness" definition (test passing ≠ fix is correct) before designing Healing History schema
- Sprint 3: prompt template for selector healing — include element role, aria, surrounding context
- Sprint 6: SQLite schema design — index by page_url + broken_selector for fast few-shot lookup
- Sprint 6: revisit "baseline snapshot on green tests" brainstorm — extend history_store.py, not a new component; needs retention strategy before implementing
- Sprint 7 (renamed: "Healing Benchmark Runner" — name now matches what it actually does): iterate CHAOS_LEVELS × shadow_dom flag (two dimensions), call get_mechanisms_for_level(), run suite, log pass rate per combination. Few-shot self-training stays in scope as a sub-component, not the headline.
- Sprint 7/8: implement `HeuristicProvider` (phoenix/ai/heuristic_provider.py) — fuzzy/Levenshtein selector matching, zero LLM calls, same BaseProvider interface — REQUIRED so benchmark proves LLM is actually adding value, not just "healing exists". Treat as an experimental control, not a third user-facing mode — always report its number alongside the LLM number in any write-up, never the LLM number alone
- Sprint 5: DONE — implemented max_attempts_total, token budget (input/output, not dollar cost), max_time_per_heal_ms via AutonomousPolicy/HealingBudget — no infinite retry loops in CI
- Sprint 3: decide whether screenshot is actually part of v1 LLM prompt (multimodal) or explicitly deferred — currently declared in HealingContext but has had zero design attention
- Sprint 6/7/8: dedicated pass on cost accounting — prompt token budgets, DOM snapshot storage size limits, history_store.py retention policy, benchmark wall-clock runtime budget — premature to size now, revisit once real numbers exist from Sprint 3/4
- Sprint 3/4: revisit context_collector.py's multiple page.evaluate() round-trips (up to 4 per failure) once real cost/timing data exists — premature to optimize now
- Sprint 5: DONE — verified Autonomous Mode against real Chaos App + Ollama with HEALING_MODE=autonomous. Confirmed min_confidence=0.75 auto-accepts good proposals (0.85-0.95) and auto-rejects bad ones (0.0, truncated JSON), zero terminal prompts either way
- Sprint 6 (NEW, pre-coding decision): `ContextCollector` becomes a router over `BaseContextCollector` subclasses (`phoenix/collector/collectors/`) — one per FailureType — instead of an if/elif ladder. `SELECTOR_NOT_FOUND` logic moves into `selector_collector.py` unchanged; this is a pure refactor with no behavior change for the existing path
- Sprint 6 (NEW, pre-coding decision): `prompt_templates.py` splits into `phoenix/ai/prompts/` with one module per FailureType (`selector_prompt.py`, `detached_prompt.py`, ...), routed via a small `get_prompt_for(failure_type)` function
- Sprint 6 (NEW, pre-coding decision, BLOCKING): introduce `HealingAction` ABC hierarchy (`SelectorReplacement`, `RetryStrategy`, `WaitStrategy`, `VisibilityStrategy`) to replace `HealingProposal` as the universal provider return shape. `ProviderResult.proposal` → `ProviderResult.action`. Requires updating `Healer`, `safe_mode.py`, `decision_logger.py`, and `response_parser.py`'s fallback path — same breadth as Sprint 5's HealingProposal→ProviderResult refactor
- Sprint 6A: DONE — `componentRemount.jsx` (`RemountTrigger.TIMEOUT` and `RemountTrigger.MOUSEDOWN`, single-component remount on LoginForm's submit button, independent `COMPONENT_REMOUNT_ENABLED` flag) + classifier extended to recognize `DETACHED_FROM_DOM` via substring match, checked before the generic SELECTOR_NOT_FOUND check. Live verification across 4 escalating configurations (200-800ms → 100-300ms → 10-30ms → deterministic mousedown) found no reproduction — deprioritized as a target failure type for this project's Locator-based interaction pattern, not proven impossible in general. See "Sprint 6A conclusion."
- Sprint 6A live run: DONE — fixed `BasePage.click()`/`fill()` not catching `HealingRejectedError`/`HealingLimitExceededError`/`HealingFailedError` and re-raising the original Playwright error, per `healer.py`'s documented (but previously unimplemented) contract. 6 new regression tests in `tests/unit/test_base_page.py`. Unrelated to `DETACHED_FROM_DOM` — found incidentally while attempting to verify Sprint 6A live
- Sprint 6B/C/D as originally scoped (`DetachedFromDomCollector`, `detached_prompt.py`, `RetryStrategy` end-to-end): PAUSED — see "Sprint 6A conclusion" above. Four escalating reproduction attempts found no `DETACHED_FROM_DOM` against this project's Locator-based interaction pattern; consistent with Playwright's documented auto-retry behavior on mid-action detachment, not confirmed as a mechanism deficiency in `componentRemount.jsx`
- Sprint 6B pre-coding diagnostics: DONE — five actionability reasons (`visible`/`enabled`/`editable`/`stable`/`receives events`) and the locator-resolution boundary confirmed empirically via real production logs plus six throwaway diagnostic tests. Superseded the plan to simply "choose NOT_VISIBLE or TIMEOUT_WAITING" — evidence points toward a two-stage model (selector resolution vs. actionability reason) rather than a flat choice between the two original enum members. See `LEARNINGS.md` Sprint 6B and `docs/gaps.md` Gap #5/#12
- Sprint 6B model decision: DONE — `FailureCategory` (`LOCATOR_RESOLUTION`/`ACTIONABILITY`/`REFERENCE`) + `ActionabilityReason` (5 values) + `ClassifiedFailure` adopted as the target design, replacing the flat `FailureType` enum internally. `HealingContext` gains `category`/`actionability_reason` flat fields; `HealingAction` gains one merged `ActionabilityStrategy` (with a `strategy: ActionabilityStrategyKind` field) replacing the separately-declared `WaitStrategy`/`VisibilityStrategy`. `ContextCollector` becomes three collectors (`locator_resolution_collector.py`, `actionability_collector.py`, `reference_collector.py`, the last dormant). See `LEARNINGS.md` "Sprint 6B (decision)"
- Sprint 6B implementation: DONE (classifier) — `classify_playwright_error()` → `parse_playwright_call_log()` rewrite is live in `phoenix/collector/failure_classifier.py`, verified against 8 real captured call logs (12 unit tests). Old `FailureType`/`classify_playwright_error()` fully removed (a first pass left it as unused dead code by mistake — caught by re-verification, not by any failing test — see "Sprint 6B (implementation)" for the full account)
- Sprint 6B implementation: DONE (`ContextCollector`/`HealingContext`) — switched to `category`/`actionability_reason` fields; `decision_logger.py` writes `failure_category`/`actionability_reason`/`failure_label`
- Sprint 6B implementation: DONE (`HealingAction`) — `phoenix/healing/actions.py` introduces `HealingAction`/`SelectorReplacement`/`ActionabilityStrategy`/`ActionabilityStrategyKind`/`RetryStrategy`; `ProviderResult.proposal` → `ProviderResult.action`; `Healer` explicitly rejects any non-`SelectorReplacement` action rather than assuming one. Behavior-preserving for the live `LOCATOR_RESOLUTION` path — no actionability recovery implemented yet. 61/61 full unit suite verified
- Sprint 6B implementation: DONE (`ContextCollector` router split) — `phoenix/collector/collectors/` package added (`base_collector.py`, `locator_resolution_collector.py`); `context_collector.py` is now a thin router. Pure refactor, zero behavior change, 64/64 full unit suite verified
- Sprint 6B: DONE — proactive repo hygiene audit (pyflakes + full-tree `pytest --collect-only`), independent of the ActionabilityCollector work — fixed a duplicate import, two stale docstrings, and deleted two THROWAWAY diagnostic test files that had survived past their own self-documented deletion point. 61/61 unit tests pass, 67/67 collect cleanly across the full `tests/` tree at the time. See "Repo hygiene audit" above
- Sprint 6B implementation: DONE (`ActionabilityCollector`, `RECEIVES_EVENTS` only) — `phoenix/collector/collectors/actionability_collector.py` gathers two independent blocker confirmations (Playwright's call log + a `document.elementFromPoint()` DOM probe) into `HealingContext.collector_metadata` (new optional field). Backed by a new, deterministic Chaos App mechanism (`pointerEventsOverlay.jsx`, third independent flag alongside `shadow_dom`/`component_remount`). `VISIBLE`/`ENABLED`/`EDITABLE`/`STABLE` still raise `NotImplementedError` — `STABLE` deliberately passed over for now, same non-determinism problem already deprioritized for `DETACHED_FROM_DOM` in Sprint 6A. 70/70 full unit suite verified. **Not yet verified live** (real browser + real Ollama) — everything so far is unit-tested against a mocked `page.evaluate()`, same caveat this project has flagged before shipping a live-verification pass for a new collector
- Sprint 6B implementation: DONE (actionability provider path) — `phoenix/ai/prompts/actionability_prompt.py` + `phoenix/ai/actionability_response_parser.py` produce and parse a real, structured `ActionabilityStrategy` for `ACTIONABILITY`/`RECEIVES_EVENTS`, routed through `OllamaProvider.analyze_failure()` by category. `Healer` still rejects `ActionabilityStrategy` as unsupported — deliberately, see "[Decision] Scope of the actionability provider slice." 90/90 unit suite verified. **Not yet verified live.**
- Sprint 6B: DONE — live verification against real Chaos App + Ollama (`llama3.2`), `HIGH` level with `selector_rotation`/`dom_mutation` overridden off + `VITE_POINTER_EVENTS_OVERLAY_ENABLED=true`, `HEALING_MODE=safe`. Confirmed via `--log-cli-level=DEBUG`: real `GET /api/tags` + `POST /api/generate` round-trip, `Healer` correctly rejects the resulting `ActionabilityStrategy`, original `PlaywrightTimeout` (with the `intercepts pointer events` call log) surfaces to pytest unchanged. No terminal prompt, no `healing_decisions.log` entry — both correctly predicted, not surprises. Proposal CONTENT (which strategy, quality of reasoning) not yet inspected — only that a real one arrives and is correctly declined. See "Live run confirms the full RECEIVES_EVENTS pipeline, end to end" above
- Sprint 6B: DONE — inspected a real `ActionabilityStrategy` proposal (`wait_and_retry`, confidence 0.83, `suggested_wait_ms=500`) via a new permanent DEBUG log line in `OllamaProvider._parse_response()`, protected by a test. Finding: the proposal was factually wrong for this specific overlay (`pointerEventsOverlay.jsx` is deliberately permanent, never disappears on its own — see design note above), and confidence didn't track the hedging visible in the model's own reasoning text — an empirical instance of Gap #11 ("confidence ≠ correctness") on the actionability path, not just the selector path. n=1, not yet generalized. See "Sprint 6B — live ActionabilityStrategy proposal inspection" above
- Sprint 6B: DONE — (b) resolved, 3 more live samples gathered on the unchanged prompt (n=4 total). `wait_and_retry` is the model's modal answer (3/4) but non-deterministic (`ollama_provider.py` never pinned `options.temperature`), and reasoning/strategy directly contradict each other in 2/4 samples. Confidence runs INVERSELY correlated with reasoning coherence in this sample — the most internally consistent response (dismiss_blocker, sample #3) got the lowest confidence (0.80), the response with a fabricated causal justification (sample #4) got the highest (0.95). `no_safe_recovery` — arguably the best-supported answer given no dismiss affordance exists — was never proposed across all 4 samples. See "three more live samples, same scenario" above
- Sprint 6B: DONE — `OLLAMA_TEMPERATURE=0` + `OLLAMA_SEED=42` pinned in `ollama_provider.py`'s shared request payload (applies to both `LOCATOR_RESOLUTION` and `ACTIONABILITY` calls). Two new tests assert directly on the sent payload. 93/93 unit suite verified. **Not yet live re-verified.** See "Pin both temperature AND seed" and "OLLAMA_TEMPERATURE/OLLAMA_SEED pinned" above
- Sprint 6B: DONE — 3 confirmatory re-runs with temperature/seed pinned, byte-for-byte identical output every time (`wait_and_retry`, confidence 0.80, same reasoning text verbatim). Confirms diagnosis (B): this is a deterministic prompt problem, not sampling noise — the model consistently states the blocker is "persistent but not transient" then picks `wait_and_retry` anyway, the entire premise of which requires transience. See "Confirmatory re-runs resolve A vs B" above
- Sprint 6B: DONE — `actionability_prompt.py` revised: self-consistency check added, single misleading example (which itself demonstrated `dismiss_blocker` for near-identical styling to the real overlay) replaced with two grounded examples (positive `dismiss_blocker` with a real affordance, corrected `no_safe_recovery` using the actual captured `chaos-pointer-events-overlay` HTML), decision steps restructured to require a SPECIFIC dismiss affordance before `dismiss_blocker` is allowed. New `test_actionability_prompt.py` (8 tests) — the prompt had zero direct test coverage before this. 101/101 unit suite verified. See "actionability_prompt.py revised — the original few-shot example was itself teaching the bug" above
- Sprint 6B: DONE — revised prompt re-verified live (3 runs, pinned temperature/seed): diagnosis is now fully correct ("persistent," "no dismiss affordance," precisely matching EXAMPLE 2's teaching), but the model still deterministically chooses `wait_and_retry` despite stating the facts that its own decision tree maps to `no_safe_recovery`. Prompt engineering fixed the diagnosis, not the decision — judged not worth further prompt iteration. See "Live re-runs on the revised prompt" above
- Sprint 6B: DONE — `actionability_policy.py` built as the architectural response: a deterministic guardrail validating `WAIT_AND_RETRY` against `collector_metadata` (structured DOM facts), not the model's reasoning text. Required first extending `ActionabilityCollector` to capture `animationName`/`transitionProperty` — without them, "positive evidence of transience" was structurally undetectable, a gap found before the validator could even be built correctly. Wired into `OllamaProvider._parse_response()`, with the correction independently logged (`logger.info`) alongside the unmodified raw proposal (existing `logger.debug`). `ActionabilityStrategy` gained `corrected_by_policy`/`original_strategy`/`policy_reason` fields. 113/113 unit suite verified. See "[Decision] LLM proposes, PhoenixQA validates" and "actionability_policy.py — and a gap found before it could even be built" above
- Sprint 6B: DONE (partial) — first live re-verification with the policy layer caught a real bug in the policy itself: `transition-property`'s CSS default is `"all"`, not `"none"` (unlike `animation-name`, whose default genuinely is `"none"`) — the original `_has_positive_transient_evidence()` compared both against the same constant, making the real browser's default value a false positive on every plain element, invisible to unit tests because every hand-written mock happened to use `"none"` for both fields. Fixed with a per-property constant and a named regression test using the real default. Also separately caught and fixed: the previous commit's `actionability_policy.py` had landed on GitHub as an empty file (editor save/`git add` race), confirmed via `git show origin/main` directly. 113/113 unit suite verified (112 on `origin/main` + 1 regression test). See "Live re-verification catches a real bug in the policy itself" above
- Sprint 6B: DONE — guardrail confirmed working live, both log lines present in the expected shape (raw `wait_and_retry` proposal unmodified, then `Policy corrected ActionabilityStrategy: wait_and_retry -> no_safe_recovery`). This closes the `RECEIVES_EVENTS` provider/policy investigation that ran from `2177d2a` through here — every link in the chain (collector → prompt → provider → policy → Healer rejection) is now live-verified, several specifically because an earlier live run surfaced something a mock couldn't. See "Guardrail confirmed working live — both log lines present, closing this slice" above
- Sprint 6B: DONE — second `ActionabilityReason` (`VISIBLE`) fully implemented AND live-verified, both modes, on the first correctly-configured attempt each. `permanent`: model self-selects `no_safe_recovery` (no correction needed). `transient` (`VITE_VISIBILITY_DELAY_MS=30500`, timed to land just after Playwright's own 30s `fill()` timeout): model self-selects `wait_and_retry` with `suggested_wait_ms` matching the collector's own observation window exactly. First live confirmation of `actionability_policy.py`'s ALLOW direction, not just its BLOCK direction. See "VISIBLE/PERMANENT confirmed live" and "VISIBLE/TRANSIENT confirmed live" above
- Architectural fact confirmed live, not a bug (see "A wrong first attempt at TRANSIENT reveals a real architectural fact"): `Healer` can only ever be invoked AFTER Playwright's own built-in action retry (default 30000ms for `fill()`/10000ms for `click()`) is fully exhausted. A chaos mechanism whose delay is shorter than Playwright's own timeout never reaches `Healer` at all — Playwright silently self-heals first. Independently rediscovers a note already made once before in Sprint 6A for a different mechanism — now confirmed as a general property of this architecture, not a one-off. Worth keeping in mind when designing any future timing-based Chaos App mechanism or `ActionabilityReason` slice
- Documentation synchronization pass, per direct discussion, now that `VISIBLE` is closed and no longer blocking it: `README.md`, `docs/known-limitations.md`, and `docs/research_hypotheses.md` (RH-2, RH-7) all still describe a pre-Sprint-6B state (old `FailureType`, single-class `ContextCollector`, `HealingProposal`, `classify_playwright_error()` "misclassifying" actionability failures) that no longer matches the code or this file. Also flagged in the same review: `README.md` overstates `AnthropicProvider` as a live, switchable option when both its methods still raise `NotImplementedError`; `docs/gaps.md` Gap #1 (what does "correct heal" mean) remains genuinely unresolved and increasingly relevant as more `ActionabilityReason` slices accumulate. This is the next piece of work, not `ENABLED`/`EDITABLE` or Option B
- Future work, explicitly tracked (per direct discussion, not silently dropped): (a) retrofit `RECEIVES_EVENTS`' evidence check from CSS-declaration-based to the same temporal-observation standard now used for `VISIBLE`, once there's a concrete reason to justify the churn (not "for consistency" alone); (b) replace `VISIBLE`'s single fixed observation window with adaptive polling (sample at intervals up to a ceiling, stop early on a detected change) — the fuller version of "observe, don't declare" that a single window only approximates
- Future work, explicitly tracked (per direct discussion, not silently dropped): (a) retrofit `RECEIVES_EVENTS`' evidence check from CSS-declaration-based to the same temporal-observation standard now used for `VISIBLE`, once there's a concrete reason to justify the churn (not "for consistency" alone); (b) replace `VISIBLE`'s single fixed observation window with adaptive polling (sample at intervals up to a ceiling, stop early on a detected change) — the fuller version of "observe, don't declare" that a single window only approximates; (c) documentation synchronization pass flagged in direct discussion: `README.md`, `docs/known-limitations.md`, and `docs/research_hypotheses.md` (RH-2, RH-7) all still describe a pre-Sprint-6B state (`FailureType`, single-class `ContextCollector`, `HealingProposal`, `classify_playwright_error()` "misclassifying" actionability failures) that no longer matches the code or this file — explicitly deferred until after the `VISIBLE` slice closes, per direct agreement, not forgotten
- Sprint 6B, genuinely open decision (still not started, no default assumed, unaffected by the `VISIBLE` work above): (A) build Option B execution (`Healer`/`BasePage` acting on a policy-approved `ActionabilityStrategy`); (B) a third `ActionabilityReason` (`ENABLED`/`EDITABLE` — `STABLE` still blocked on a deterministic Chaos App mechanism). Comparing `llama3.2` against a larger/cloud model (`AnthropicProvider`, currently a stub) remains a legitimate future research question but does not block or substitute for the policy layer already in place
- Future cleanup, explicitly deferred, not forgotten: migrate `phoenix/ai/prompt_templates.py` → `phoenix/ai/prompts/selector_prompt.py` for consistency with the new `prompts/` package, once it's not competing with an unrelated feature commit's diff
- Gap #13 (NEW): the whole model depends on Playwright's human-readable diagnostic text, not a documented API — `ClassifiedFailure.raw_message` always retains the full call log as a mitigation, and a Playwright version bump deserves a manual spot-check, not just green CI, until something more structured exists
- Gap #14 (NEW): `LocatorResolutionCollector` still cannot distinguish *why* a locator never resolved (genuine selector drift vs. conditionally-not-yet-mounted element vs. wrong app state) — Playwright's message is identical in all three cases. Not blocking the model's adoption; `SelectorReplacement` stays the default action for this category until a better signal is found
- Decisions #1-4 from Sprint 6 pre-coding (action-recovery reframing, polymorphic `ContextCollector`, split prompts, `HealingAction` hierarchy) are UNAFFECTED by the redirect — they generalize across failure types, not specifically around `DETACHED_FROM_DOM`
- Sprint 8 (NEW, pre-coding decision, per direct discussion): sequencing set to C (baseline) → narrow A (`VISIBLE` execution only) → B only if evidence justifies it — not the Sprint 6C-D fork's original C → B → A. Baseline split into two pieces, not one universal `HeuristicProvider`: `HeuristicProvider` (fuzzy/Levenshtein, `LOCATOR_RESOLUTION` only, original Gap #9 scope) + a new `PolicyOnlyProvider` (name not finalized, `ACTIONABILITY`/`VISIBLE` only, zero LLM calls, decides directly off `collector_metadata` using the same rule `actionability_policy.py` already encodes as a guardrail). Comparison scope deliberately small (existing Chaos App mechanisms, no new benchmark matrix) — enough to answer "is there a difference," not to produce the full multi-level CHAOS_LEVELS × shadow_dom table. Neither provider implemented yet. See `LEARNINGS.md` "Sprint 8 (pre-coding)" and `docs/gaps.md` Gap #9
- Sprint 8 implementation: DONE (both baseline providers) — `phoenix/ai/heuristic_provider.py` (`LOCATOR_RESOLUTION`, fuzzy matching via stdlib `difflib` not `python-Levenshtein`, reuses `tokenize_selector()`) and `phoenix/ai/policy_only_provider.py` (`ACTIONABILITY`/`VISIBLE`, promotes `actionability_policy.py`'s own evidence rule to be the decision-maker). Caught a real bug via its own test suite before any live use: an earlier version multiplied similarity by attribute weight, which let a low-weight attribute (`id`) mathematically fail the match threshold even on a PERFECT textual match — fixed by using weight only as a tiny tie-break nudge, never a discount on similarity itself. 16 new unit tests, 150/150 full suite, pyflakes clean. **Not yet run as an actual comparison against `llama3.2`** — this is the implementation, not the benchmark result itself; see `LEARNINGS.md` "[Implementation] Both baseline providers built"
- Sprint 8 comparison tooling: DONE — `scripts/compare_baselines.py`, a standalone (non-pytest, non-CI) script that triggers a real Playwright failure, collects ONE shared `HealingContext`, and runs both the baseline provider and `OllamaProvider` against it for a fair side-by-side. Caught a real bug via its own test suite before any live run: `baseline_provider` was derived from `type(action).__module__`, identical for both baseline providers since that's just where the dataclasses live — fixed with an explicit, independently-tested mapping dict. 13 new unit tests (mocked, no live browser), 163/163 full suite, pyflakes clean. **The actual live run — pointing this at a real Chaos App + Ollama — has still not happened.** See `LEARNINGS.md` "[Implementation] Comparison script built"
- Sprint 8 narrow baseline slice: COMPLETE — all three planned live comparisons run (`locator_resolution` n=3, `visible_permanent` n=1, `visible_transient` n=1). Baseline provider matched `llama3.2` exactly, 5/5, always at higher confidence and zero cost/latency vs. `llama3.2`'s real token cost and 5.4–15.8s per call. Two real bugs caught live along the way: a `chaos_app/.env` config gotcha (testing `ACTIONABILITY` against a fixed selector requires `selector_rotation` forced OFF, or the failure misclassifies as `LOCATOR_RESOLUTION` before the actionability mechanism ever matters — now documented in `docs/known-limitations.md`), and a real `compare_baselines.py` bug (`ActionabilityReason`/`ActionabilityStrategyKind` Enum fields not JSON-serializable via plain `json.dumps()` — fixed with a `_json_default()` handler, 3 regression tests, 166/166 full suite). **Open decision for next session, not yet made:** whether this 5/5 result — explicitly the simplest tested case of each category per Gap #15 Threat 2 — is sufficient to move to narrow `VISIBLE` execution (Option A, narrowed), or whether `locator_resolution` at `MEDIUM`/`HIGH` with `dom_mutation` (untested, could produce a genuine near-tie) should be checked first. See `LEARNINGS.md` "[Conclusion] Sprint 8's narrow baseline slice — all three planned comparisons done"
- Sprint 8 `MEDIUM`-level check: DONE — `locator_resolution` re-run at `VITE_CHAOS_LEVEL=MEDIUM` (`dom_mutation` active), n=3, still 3/3 — baseline now 8/8 total across `LOW`+`MEDIUM`. Confirmed `dom_mutation` tests landmark-walk robustness, not candidate ambiguity, as predicted — no near-tie surfaced. Incidental real finding: `HeuristicProvider` confidence varies (0.76 vs 1.00) depending on whether `selectorRotation.js`'s random suffix happens to contain a digit (`tokenize_selector()`'s rotation-suffix regex only strips suffixes with ≥1 digit, by deliberate Sprint 2 design) — did not affect correctness in any sample, but is a real, now-documented source of confidence variance. `HIGH` skipped as redundant (`async_delay` never touches `LoginForm`). **New idea, not yet built:** a `ticket_row_ambiguity` scenario against `TicketList`'s 3 structurally-identical rows — a genuine near-tie candidate, unlike `dom_mutation`. See `LEARNINGS.md` "[Verification] Fourth live comparison run"
- Gap #16 (NEW): `ticket_row_ambiguity` investigated and deprioritized — `LocatorResolutionCollector`'s candidate scan doesn't match `<tr>` at all (outside its `input, button, select, textarea, label, a, [role]` scope), and even fixed, `TicketList`'s rotation design wouldn't produce a genuine tokenwise tie (each row's rotated name stays ticket-ID-specific). Decided NOT to pursue — would need production-code changes solely to serve one test. **Moving to Option A, narrowed: `Healer` execution support for an approved `ActionabilityStrategy`, scoped to `VISIBLE` only** — next concrete design step, not yet started. See `LEARNINGS.md` "[Decision] `ticket_row_ambiguity` deprioritized"
- Sprint 8 Option A (narrowed): IMPLEMENTED — `Healer` executes `VISIBLE`'s `WAIT_AND_RETRY` (waits via `page.wait_for_timeout()`, capped at `MAX_ACTIONABILITY_WAIT_MS=5000`, then retries with the SAME original selector — no `BasePage` changes needed) and correctly declines `NO_SAFE_RECOVERY`/low-confidence in both modes. `RECEIVES_EVENTS` untouched, still proposal-only (regression-tested). `decision_logger.py` generalized to handle both `HealingAction` shapes without crashing; new `request_human_review_actionability()` in `safe_mode.py`, tested directly (not just via monkeypatch). 19 new unit tests, 185/185 full suite, pyflakes clean. **Live verification against a real Chaos App + Ollama still not done** — next concrete step. See `LEARNINGS.md` "[Implementation] Option A, narrowed"
- Sprint 8 Option A: LIVE-VERIFIED — `WAIT_AND_RETRY` confirmed end-to-end against real Chaos App + Ollama (`test_invalid_credentials` passed). A `safe_mode.py` file-corruption bug (self-import, broke CI collection entirely) was caught and fixed along the way — pyflakes structurally cannot catch this class of bug (static analysis doesn't execute imports). Also found: `VITE_VISIBILITY_DELAY_MS=30500`'s margin against the collector's `1200ms` observation window is too tight (`500ms`) — real system jitter can and did cause `NO_SAFE_RECOVERY` on one run, `WAIT_AND_RETRY` on the next, same mechanism. Widen to `~32000` and re-test — not yet done. See `LEARNINGS.md` "[Verification]" entries for both findings
- Sprint 8 Option A margin: CORRECTED AND CONFIRMED — `32000` (the previous recommendation) was based on wrong reasoning about how the observation window works (treated as open-ended, actually fixed-width `[T, T+1200]`) and made results WORSE (0/2, deterministic miss). Correct value: `VITE_VISIBILITY_DELAY_MS=30800` (middle of the window, not past its edge) — re-tested, 2/2 passed consistently. Option A (narrowed) is now genuinely, reliably verified end-to-end, not just observed once. See `LEARNINGS.md` "[Verification] Margin correction"
- Sprint 8 Option A Safe Mode UX: LIVE-CONFIRMED — `request_human_review_actionability()` renders correctly in a real terminal, accept path works identically to Autonomous Mode's execution. Reject path (`n`) not yet exercised live (unit-tested only) — minor coverage gap, not an open correctness question. See `LEARNINGS.md` "[Verification] confirmed live in a real terminal"
- Sprint 8 Option A widened to `RECEIVES_EVENTS`: DONE — `WAIT_AND_RETRY`/`NO_SAFE_RECOVERY` execution now shared by both `VISIBLE` and `RECEIVES_EVENTS` (`DISMISS_BLOCKER` still excluded, no DOM-validated guardrail exists for it). Methods renamed `_execute_wait_and_retry_safe/_autonomous` to stop lying about scope. Caught and fixed a real gap via a new test: `action.reason` wasn't cross-checked against `context.category`, now fixed with an explicit `FailureCategory.ACTIONABILITY` guard. 188/188 full suite, pyflakes clean. **Not yet live-verified for `RECEIVES_EVENTS`** — next step. See `LEARNINGS.md` "[Implementation] Execution widened to RECEIVES_EVENTS"
- Chaos App: `pointerEventsOverlay.jsx` gained a TRANSIENT mode (mirrors `visibilityDelay.jsx`) — `RECEIVES_EVENTS`' `WAIT_AND_RETRY` had NO way to be live-tested before this, since the overlay was permanent-only. Migration (not addition): `active` boolean → `mode`/`delayMs`, threaded consistently, verified via a real `npm run build`. Also fixed a stale `30500` recommendation for `VITE_VISIBILITY_DELAY_MS` in `chaos_app/.env.example`. **The actual live pytest run — still not done.** See `LEARNINGS.md` "[Implementation] pointerEventsOverlay.jsx gains a TRANSIENT mode"
- Sprint 8 Option A `RECEIVES_EVENTS` widening: LIVE-VERIFIED — `WAIT_AND_RETRY` confirmed end-to-end (2/2, `healing_decisions.log` shows `receives_events`/`wait_and_retry`/`accepted:true`/`autonomous`). First attempt (`VITE_POINTER_EVENTS_OVERLAY_MS=3000`) too short — overlay vanished before `click()` was first attempted at all, mirror-image of `VISIBLE`'s margin mistake in the opposite direction. Corrected to `15000`, works. Curiosity: model's `suggested_wait_ms=3000` didn't match its own stated "15 seconds" reasoning, but pipeline latency (click timeout + LLM round-trip) already exceeded the overlay's lifetime by the time the wait even started, so it didn't matter. See `LEARNINGS.md` "[Verification] Live confirmation: RECEIVES_EVENTS' WAIT_AND_RETRY execution"
- Third `ActionabilityReason` (`ENABLED`): DECIDED AND IMPLEMENTED — mirrors `VISIBLE`'s evidence model (observed state change), not `RECEIVES_EVENTS`' (declared CSS capability). Full vertical slice: `disabledState.js` hook (Chaos App, `npm run build`-verified), `ActionabilityCollector._collect_enabled_context()`, `enabled_prompt.py`, `validate_enabled_strategy()`, `OllamaProvider` dispatch, AND `Healer` execution widened in the same pass (no `DISMISS_BLOCKER`-style risky third strategy for this reason, so no reason to split into two review cycles like `RECEIVES_EVENTS` needed). Caught and fixed a real, previously-undiscovered docstring bug in already-shipped `VISIBLE` code along the way (see [Decision + Implementation] entry) — two new regression tests close a real gap in `VISIBLE`'s own test coverage, not just `ENABLED`'s. 26 new tests, 214/214 full suite, pyflakes clean. ~~Not yet live-verified~~ — DONE, 2/2 consistent, after a longer margin-finding story than VISIBLE/RECEIVES_EVENTS (three wrong config values corrected only by direct measurement, not more arithmetic). Working value: `VITE_DISABLED_STATE_MS=11200`. See `LEARNINGS.md` "[Decision + Implementation] Third ActionabilityReason — ENABLED" and "[Verification] Live confirmation: ENABLED's WAIT_AND_RETRY execution"
- "Mały porządek": DONE — chaos mechanism margin comments now name `DEFAULT_TIMEOUT`/`HEALING_TIMEOUT` explicitly. Found and fixed a real bug along the way: `fill()` never actually used `HEALING_TIMEOUT` (silently relied on Playwright's own matching-by-coincidence default) — now wired explicitly, mirroring `click()`. Added `fill()`'s missing successful-heal-retry test (existed for `click()`, not `fill()`). Removed a genuinely unused import in `chaos_login_page.py`. Also fixed a real regression: the previous commit's `.env.example` edit for `VITE_DISABLED_STATE_MS` hadn't actually landed despite the commit message claiming it had. 215/215, pyflakes clean. No confirmed margin VALUES changed — only their documented derivation. See `LEARNINGS.md` "[Implementation] Mały porządek"
- Baseline comparison widened to `ENABLED`: `PolicyOnlyProvider` scope-check widened to `{VISIBLE, ENABLED}`, hardcoded `reason=VISIBLE` replaced with `reason=context.actionability_reason` (a real latent bug this fixed before it ever fired). `scripts/compare_baselines.py` gained `enabled_permanent`/`enabled_transient` scenarios (click() on the login button, not fill()). 10 new tests, 224/224 full suite, pyflakes clean. **Not yet run live** — the tooling exists, nobody has pointed it at a real Chaos App + Ollama for `ENABLED` yet. See `LEARNINGS.md` "[Implementation] Baseline comparison widened to ENABLED"