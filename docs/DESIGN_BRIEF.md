# HELIX AI — Design Brief

Direction: **Permit to Work**. It was chosen on the Impeccable decision page on 2026-12-21 (seed 4a097bd0). The binding contract lives in `.impeccable/surfaces/src-app.md`, and this brief expands it for implementation. Build path: code-first (no comps). DESIGN.md is written **after** the build, from the shipped UI, by the Impeccable documenter.

## 1. Visual identity

The world is ISO 7010 safety signage plus the site permit-to-work form. Building-materials staff know it from yard signage, safety data sheets and site deliveries. Engineers read it at once as "gated, audited actions". It carries the product thesis: **every agent action is a permit**. Reads run under a green safe-condition mark; every write waits behind a signed gate.

The interface refuses chat bubbles with the trace hidden in a drawer, gradient or glow "AI" styling, and sparkle icons.

## 2. Design philosophy

1. **Show the work.** The trace is a first-class panel, not a debug view.
2. **Signs mean something.** A shape plus colour plus label encodes the class of each tool and state, and never decorates. Yellow appears only where a human must decide.
3. **Forms, not cards.** Permits are numbered sections with sign-off boxes, laid out with hairline rules and whitespace. Panels carry no border chrome or drop shadows.
4. **Numbers are big and tabular.** Counts, latencies and tokens are set large in tabular figures, so they scan like a sign.
5. **Snap, don't drift.** State changes are a 90 ms two-step snap (`steps(2)`), like a sign flipping. Easing curves are not used for state. Users with `prefers-reduced-motion` get instant changes.

## 3. Target experience

| Moment | Target feeling | How |
|---|---|---|
| First minute (evaluator) | "I can see exactly what it did." | Lands in `/chat` with a showcase prompt; the live permit fills step by step |
| Asking a policy question | Confident | Inline citation codes `DOC-04 p.3`; click opens the exact passage |
| A write is proposed | Deliberate, in control | The yellow-black barrier band, a plain-language summary of the ticket, Approve (blue) / Reject |
| Quota exhausted | Informed, not stuck | A clear banner and "Replay a recorded run", labelled "Recorded run" |

## 4. Information architecture and navigation

A 56 px icon nav rail (labelled tooltips, expandable to 220 px with labels) on the left:

```
Dashboard        /dashboard
Chat             /chat            (default after sign-in)
Agent runs       /agent-runs      (badge: pending approvals, role="status")
Knowledge        /knowledge       (admin: upload)
Evaluations      /evaluations     (admin)
Settings         /settings
```

Top bar: page title and permit code where relevant (`RUN-0192`), the org name with a "DEMO" plate, the quota meter, and the user menu (sign out). On mobile the rail becomes a bottom tab bar with 5 items; Settings moves into the user menu.

## 5. Layout system

- 12-column fluid grid, 24 px gutters, max content width 1440 px. 4 px base unit; spacing scale 4, 8, 12, 16, 24, 32, 48, 64.
- `/chat` (the first viewport): rail 56 · chat column fluid (`minmax(0,1fr)`, readable line length ≤ 72ch) · permit panel 380 px. Below 1200 px the permit becomes a resizable bottom sheet. Below 768 px it becomes a full-screen "View permit" route with a live step count.
- `/agent-runs/[id]`: the permit form at full width, with sections 1 Request, 2 Work items, 3 Sign-off, 4 Result, 5 Usage.
- Dense tables (documents, runs, evaluations) use 40 px rows. Below 768 px they become stacked rows inside an `overflow-x-auto` wrapper; they never break the layout.

## 6. Typography

| Role | Face | Notes |
|---|---|---|
| UI and body | **Overpass** (variable, self-hosted via `next/font`) | A Highway Gothic descendant, so it carries signage DNA while staying a workhorse UI face. Body 15/24 and 14/20 in dense tables |
| Numerals | Overpass with `font-variant-numeric: tabular-nums` | Metric figures 32–48 px, weight 700 |
| Codes and arguments | **Overpass Mono** | `RUN-0192 #4`, `DOC-04 p.3`, JSON args. 13/20 |

Scale: 12 · 13 · 14 · 15 · 18 · 22 · 28 · 36 · 48. Headings use more space above than below. Text is never smaller than 12 px.

## 7. Colour system (Restrained + signal)

The scene is a support agent at a trade counter or back office under daylight fluorescents, with evaluators at office desks. That makes the theme **light**. Dark mode is out of MVP scope.

| Token | Value | Use |
|---|---|---|
| `--ground` | #F2F3F1 | App background (cool galvanised, not cream) |
| `--surface` | #FFFFFF | Form panels |
| `--ink` | #16191C | Text |
| `--ink-muted` | #5B6166 | Secondary text (meets 4.5:1 on `--ground`, verified at build) |
| `--rule` | #D5D8D4 | Hairlines |
| `--mandatory` | #0B5394 | Primary actions, links, focus ring (ISO blue) |
| `--safe` | #1E7B4A | Read tools, success |
| `--warning` | #F2C200 | **Only** approval gates and AWAITING_APPROVAL; always with black text and the barrier band |
| `--prohibition` | #C1272D | Denied, failed, destructive |

Exact contrast pairs are verified with the detector at build time. Chart palettes are set with the dataviz skill when the charts are built; they are not chosen here.

## 8. Sign system (tool and state encoding)

| Shape (SVG, 16/20 px) | Colour | Meaning | Text label always shown |
|---|---|---|---|
| Square | safe | Read tool: `search_knowledge`, `lookup_product`, `get_order_status` | "Read" |
| Triangle | warning | Write that needs approval: `create_support_ticket` | "Needs approval" |
| Circle | mandatory | Approved / instruction executed | "Approved" |
| Circle with slash | prohibition | Rejected, denied, failed | "Rejected" / "Failed" |
| Hollow square, pulsing in steps | ink-muted | Running | "Running" |

## 9. Component library

shadcn/ui primitives (Button, Dialog, AlertDialog, Sheet, Table, Tabs, Form, Input, Select, Tooltip, Toast/Sonner, Skeleton, Badge) restyled to the tokens above: square corners (radius 2 px), no shadows, 1 px rules. Product components:

| Component | Notes |
|---|---|
| `NavRail`, `TopBar`, `QuotaMeter`, `DemoPlate` | App shell |
| `MetricFigure` | Large tabular numeral, label and delta |
| `DocumentUploader` | Drag and drop plus picker; client-side type and size check; ingestion progress per file |
| `DocumentTable`, `IngestionStatus` | Status uses sign shape, label and chunk count |
| `ChatThread`, `Composer`, `CitationCode`, `CitationViewer` (Sheet) | Streaming tokens; codes are buttons that open the passage with the cited text highlighted |
| `Permit` (live trace), `WorkItem`, `ToolCallInspector` | Numbered work items; args and result as mono JSON, collapsible; ms and tokens |
| `BudgetStrip` | Fixed-length iteration and token budget; fills, never overflows |
| `ApprovalGate` | Barrier band, ticket summary, note field, Approve / Reject. AlertDialog when opened from the runs list |
| `EvalScoreboard`, `MetricDeltaChart` | Baseline vs current per metric (grouped or dumbbell bars, not radar: precise comparison needed) and a raw data table fallback |
| `ReplayBanner` | Quota state and the replay entry point |

## 10. Responsive behaviour

Breakpoints at 640, 768, 1024, 1200 and 1440. Mobile first. No horizontal page scroll. Touch targets ≥ 44 × 44 px. The permit panel's three placements are described in §5.

## 11. Accessibility (WCAG 2.2 AA)

- Keyboard: every control reachable; visible 2 px `--mandatory` focus ring with offset; Esc closes sheets and dialogs; focus returns to the trigger.
- Streaming: the message list is `role="log"`. Token updates are **not** announced one by one; a single `role="status" aria-atomic="true"` announces "Answer ready, 3 sources" when the answer finishes. Tool steps announce as "Step 2 of 5: get_order_status succeeded".
- Approval: when a gate appears, focus moves to its heading, and its buttons say what they do ("Approve ticket TCK draft").
- Status is never shown by colour alone: shape plus text label (§8).
- Auth forms allow paste and password managers (`autocomplete="current-password"`).
- `prefers-reduced-motion`: snaps become instant, and there is no pulse.

## 12. States (every page)

| State | Pattern |
|---|---|
| Loading | Skeletons shaped like the final layout (form rows, table rows), not spinners. The cold DB wake shows "Waking the database…" after 1.5 s |
| Empty | A plain sentence plus the next action, e.g. Knowledge: "No documents yet. Upload a policy PDF to make it searchable." and the Upload button. Runs: "No runs yet. Ask something in Chat." |
| Error | Inline, near the cause, with the problem-details `title`, a request ID for support, and Retry. Toasts only for background results |
| AI states | `thinking`, `retrieving`, `calling_tool`, `generating`, `awaiting_approval`, `insufficient_context` (a "Not in the knowledge base" notice, no citations), `quota_exceeded` (ReplayBanner), `failed` (reason plus "View trace") |

## 13. Persuade surface (later)

The public overview/landing route (`/`) is a separate Persuade surface with its own Impeccable round after the app is built. Until then `/` redirects signed-out visitors to `/login`, which carries a one-line product statement and the "Try the demo" buttons.
