---
name: HELIX AI
description: Enterprise knowledge and operations agent with traceable, approval-gated tools.
colors:
  ground: "#f2f3f1"
  surface: "#ffffff"
  wash: "#e6e8e5"
  rule: "#d5d8d4"
  edge: "#767c80"
  ink: "#16191c"
  ink-muted: "#5b6166"
  mandatory: "#0b5394"
  safe: "#1e7b4a"
  warning: "#f2c200"
  prohibition: "#c1272d"
typography:
  display:
    fontFamily: "Overpass, system-ui, sans-serif"
    fontSize: "48px"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "-0.025em"
  metric:
    fontFamily: "Overpass, system-ui, sans-serif"
    fontSize: "36px"
    fontWeight: 700
    lineHeight: "40px"
    fontFeature: "tnum"
  headline:
    fontFamily: "Overpass, system-ui, sans-serif"
    fontSize: "22px"
    fontWeight: 700
    lineHeight: "28px"
  title:
    fontFamily: "Overpass, system-ui, sans-serif"
    fontSize: "18px"
    fontWeight: 700
    lineHeight: "28px"
  body:
    fontFamily: "Overpass, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: "24px"
  body-dense:
    fontFamily: "Overpass, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: "20px"
  label:
    fontFamily: "Overpass, system-ui, sans-serif"
    fontSize: "13px"
    fontWeight: 600
  caption:
    fontFamily: "Overpass, system-ui, sans-serif"
    fontSize: "12px"
    fontWeight: 400
  code:
    fontFamily: "Overpass Mono, ui-monospace, monospace"
    fontSize: "13px"
    fontWeight: 700
rounded:
  all: "2px"
spacing:
  "1": "4px"
  "2": "8px"
  "3": "12px"
  "4": "16px"
  "6": "24px"
  "8": "32px"
  "10": "40px"
  "12": "48px"
components:
  button-primary:
    backgroundColor: "{colors.mandatory}"
    textColor: "{colors.surface}"
    typography: "{typography.body-dense}"
    rounded: "{rounded.all}"
    padding: "0 16px"
    height: "44px"
  button-destructive:
    backgroundColor: "{colors.prohibition}"
    textColor: "{colors.surface}"
    rounded: "{rounded.all}"
    padding: "0 16px"
    height: "44px"
  button-outline:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.all}"
    padding: "0 16px"
    height: "44px"
  button-outline-hover:
    backgroundColor: "{colors.wash}"
  button-ghost:
    textColor: "{colors.ink}"
    rounded: "{rounded.all}"
    padding: "0 16px"
    height: "44px"
  button-ghost-hover:
    backgroundColor: "{colors.wash}"
  input:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.all}"
    padding: "4px 12px"
    height: "44px"
  rail-item:
    textColor: "{colors.ink-muted}"
    size: "44px"
  rail-item-active:
    backgroundColor: "{colors.wash}"
    textColor: "{colors.ink}"
  page-tab:
    textColor: "{colors.ink}"
    typography: "{typography.code}"
    padding: "0 12px"
    height: "44px"
  page-tab-active:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.surface}"
  demo-plate:
    textColor: "{colors.ink}"
    typography: "{typography.code}"
    padding: "2px 6px"
  tooltip:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.surface}"
    rounded: "{rounded.all}"
    padding: "6px 12px"
---

# Design System: HELIX AI

## Overview

**Creative North Star: "The Site Permit"**

HELIX AI is set like the paperwork and signage of a building-materials yard: a cool galvanised ground, black ink, hairline rules, and ISO 7010 safety shapes that say what state a thing is in. The interface reads as a form to be filled and signed, not a set of cards to browse. Information sits in ruled rows and labelled fields; numbers are set large and tabular so they scan like a sign; reference codes (`DOC-08 p.1 #1`) are mono and clickable.

Density is operational. Tables run 40px-class rows, headings are bold and close to their content, and colour is held back so the few signal colours mean something. Depth comes only from tone (ground, surface, wash) and 1px rules; nothing floats, nothing glows. State changes snap in two hard steps over 90ms instead of easing, and the running sign blinks rather than fades. Users who ask for reduced motion get instant changes and no blink.

The light theme is the only theme. The shipped surfaces are sign-in, register, the Knowledge list, the document detail, Chat with its live permit, approval gate and replay banner, the Agent runs list and the run permit page, the Dashboard, Evaluations with the scoreboard and run detail, Settings, the quota meter in the top bar, the rail expanding to 220px, and the not-found page. No surface is planned and unbuilt.

**Key Characteristics:**
- Cool galvanised ground with white form surfaces and 1px hairlines; no shadows anywhere.
- One action colour (ISO mandatory blue) plus three safety signal colours, each bound to a meaning.
- ISO 7010 sign shapes with a written label for every status.
- Overpass for UI and big tabular figures; Overpass Mono for codes. "Helix Dot" is not a brand face: it is a unicode-range shim (U+00B7 only, from the system sans) because Overpass draws the middle dot with zero advance.
- 2px corners on every primitive.
- 90ms two-step snaps; no easing curves on state.

## Colors

A restrained, near-neutral daylight palette with four safety colours that only appear when they carry meaning.

### Primary
- **ISO Mandatory Blue** (mandatory): every primary action, every link, the 2px focus ring, the caret, text selection, the active rail marker, the active mobile tab border, and the drag-over edge of the uploader. If it is blue, it is something you can act on or the place you are.

### Secondary
- **Safe-Condition Green** (safe): fill of the square sign for Ready and Read states. Never used for buttons or text.

### Tertiary
- **Prohibition Red** (prohibition): the slashed-circle sign for Failed and Rejected, error text under fields and in tables, the destructive button, and the Delete ghost action.
- **Safety Yellow** (warning): the triangle sign for "Needs approval", the approval gate's yellow-black barrier band, and the pending-approvals count on the rail. Reserved for approvals.

### Neutral
- **Galvanised Ground** (ground): app background, top bar, secondary and muted fills.
- **Form White** (surface): the nav rail, the mobile tab bar, inputs, the uploader, dialogs, menus.
- **Wash** (wash): hover fill on rows, rail items, ghost and outline buttons, the active rail item, and the targeted chunk row. Derived from ground.
- **Hairline** (rule): every 1px divider: table row rules, section rules, rail edge, top bar edge.
- **Control Edge** (edge): input borders and the dashed uploader border. Chosen to keep 3:1 against white for non-text contrast.
- **Ink** (ink): body text, headings, the HX mark, the active page tab fill, tooltip fill, the DEMO plate and avatar frames.
- **Muted Ink** (ink-muted): secondary text, table headers, field hints, the hollow Running sign, inactive nav icons.

### Named Rules
**The Yellow Means Decide Rule.** Safety yellow appears only where a human must approve a write, always with black ink. It is never a highlight, badge, or warning tint.

**The Blue Acts Rule.** Mandatory blue marks things you can act on and where you are. Do not use it for decoration, headings, or charts.

## Typography

**Display Font:** Overpass (with system-ui, sans-serif), self-hosted via `next/font`
**Body Font:** Overpass
**Label/Mono Font:** Overpass Mono (with ui-monospace, monospace)

**Character:** A Highway Gothic descendant carries road-sign DNA while staying a plain UI workhorse; its mono sibling sets codes that read like stencilled permit numbers.

The root font size is 15px. Every type step is pinned in px in `@theme` (12, 13, 14, 15, 18, 20, 22, 28, 36, 48) so none of them drifts with the root.

### Hierarchy
- **Display** (700, 48px, line-height 1, tracking -0.025em): the HELIX AI wordmark on the sign-in and register pages only.
- **Metric** (700, 36px / 40px, tabular figures): counts on the document header (pages, chunks, size) and the dashboard and evaluation figures.
- **Headline** (700, 22px / 28px): page H1 ("Documents", the document filename, "Sign in").
- **Title** (700, 18px / 28px): top bar page title, section H2s ("Chunks"), error headings.
- **Body** (400, 15px / 24px): default text; chunk passages capped at 75ch.
- **Body dense** (400, 14px / 20px): tables, form labels, button text, status lists.
- **Label** (600, 13px): table column headers, field-meta `dt` labels, field errors and hints at 400.
- **Caption** (400, 12px): mobile tab labels, the DEMO plate, user role. Nothing goes below 12px.
- **Code** (Overpass Mono, 13px, 700 for the code itself, 400 for its metadata): `DOC-08`, `p.1`, `#1` (passages count from 1), `RUN-0034`, request IDs, error digests, page filter tabs.

### Named Rules
**The Codes Are Mono Rule.** Every reference code, page marker, chunk index and request ID is set in Overpass Mono. Prose never is.

**The Big Tabular Number Rule.** Counts that matter are set at the metric size in tabular figures with a small muted label above, without a tile or border around them.

## Layout

The authenticated shell is a fixed-width icon rail on the left (`w-14`, sticky, full height, white, right hairline), a sticky top bar (`h-14`, ground, bottom hairline) carrying the page title, org name, DEMO plate and user menu, and a main area padded 16px on mobile and 32px from 768px. Content columns cap at `max-w-6xl`.

Below 768px the rail becomes a fixed bottom tab bar of five items (Settings moves into the user menu), each at least `min-h-14`, with safe-area padding; main content gets bottom padding to clear it. Tables collapse to stacked rows below 768px (code and full filename, then sign and counts with units spelled out), and the Added column hides below 1024px. There is no horizontal page scroll.

Sign-in and register use a two-column grid from 768px (product statement left, a 400px form column right) with system status beneath the statement; on mobile the status moves below the form.

Spacing follows a 4px step (`--spacing: 4px`, pinned in px because the root is 15px); the reused steps are 1, 2, 3, 4, 6, 8, 10 and 12. Sections stack with 24 to 32px gaps; ruled lists use 8 to 12px vertical row padding. Headings sit close to what they label.

Measured in the browser: the rail and top bar are 56px, controls and rail items are 44 × 44px, and the touch-target floor holds. axe reports zero WCAG 2.1 A/AA violations on every route at 1440 and 390 (`tests/e2e/a11y.spec.ts`).

Every authenticated page opens with a "Skip to content" link to `main#main`: visually hidden until focused, then fixed top-left as an ink block with white 14px semibold text.

`/chat` fills the viewport under the top bar: the conversation column (thread, then the composer pinned to the bottom) and, from 1200px, a 380px white permit panel on the right behind a hairline. Below 1200px a "View permit · n work items" row opens the permit as a bottom sheet (70dvh from 768px, full screen below), and the sheet opens itself when a write starts waiting for approval. `/agent-runs/[id]` is the permit as a form: the mono run code as the H1, then numbered sections 1 Request, 2 Work items, 3 Sign-off, 4 Result, 5 Usage, capped at `max-w-4xl`. Its model-calls table stacks into wrapped rows below 768px, the same pattern as the runs table: the mono call code on its own line, then the counts in muted tabular figures. The rail expands to 220px with labels and remembers the choice.

## Elevation & Depth

The system is flat. Every Tailwind shadow token is overridden to none, so primitives that ask for `shadow-md` or `shadow-lg` render flat. Depth is carried by tone: ground behind, white surfaces for chrome and inputs, wash for hover and current state. The only overlay is the dialog scrim, ink at 40% opacity.

### Named Rules
**The Hairline Not Shadow Rule.** Separate things with a 1px rule or a tone step, never a shadow, glow, or blur.

**The Form Not Card Rule.** Groups of content are ruled rows (`border-y` plus row dividers), not bordered or filled cards. Panels carry no border chrome.

## Shapes

Every radius token resolves to 2px, so corners read square at a glance while avoiding a hairline-sharp edge. Borders are 1px, in rule for dividers, edge for inputs, and ink for the DEMO plate and avatar frame. The uploader is the one dashed border: dashed edge at rest, solid mandatory blue while a file is dragged over it. The ISO sign shapes (square, triangle, circle, slashed circle, hollow square) are the system's only geometry with meaning; they are drawn as 16px or 20px inline SVG.

### Named Rules
**The 2px Corner Rule.** Nothing is rounder than 2px: no pills, no rounded cards, no circular avatars. The avatar is a square ink-framed monogram.

## Components

### Signs (signature component)
The ISO 7010 sign set, always shape plus a written label, never colour alone.
- **Ready / Read:** filled safe-green square.
- **Needs approval:** safety-yellow triangle with an ink stroke. Shown on the waiting work item, the permit header, the gate heading, the runs table and the thread's "Waiting for sign-off · RUN-xxxx" line.
- **Approved:** filled mandatory-blue circle.
- **Failed / Rejected:** prohibition-red circle with a diagonal slash.
- **Running / Processing / Queued:** hollow muted-ink square that blinks in two hard steps (1.2s, `steps(1)`), static under reduced motion.
- **Size:** 16px inline, 20px in error headings; 0.5rem gap to the label.

### Buttons
- **Shape:** square-cornered (2px), 2.75rem tall, 1rem horizontal padding, 14px semibold label.
- **Primary:** mandatory blue fill, white text; hover drops to 90% opacity.
- **Destructive:** prohibition red fill, white text; used only inside a confirm dialog.
- **Outline:** white fill with a hairline border; hover fills wash. Used for the demo sign-in pair.
- **Ghost:** no fill; hover fills wash. Row actions (Retry, Delete in red text) and the user-menu trigger.
- **Hover / Focus:** colour changes that keep foreground and background in place snap over 90ms in two steps; focus is a 2px mandatory outline offset 2px. Disabled is 50% opacity.

### Inputs / Fields
- **Style:** white fill, 1px edge border, 2px corners, 2.75rem tall, 0.75rem side padding; label above in 14px medium.
- **Focus:** 2px mandatory outline, offset 2px. The caret is mandatory blue.
- **Error / Hint:** a 13px semibold prohibition-red line beneath, linked by `aria-describedby`; hints are 13px muted. Form-level failures render as a ruled block with the failed sign and a mono request ID.

### Navigation
- **Rail:** 2.75rem square icon items with tooltips to the right; inactive icons muted ink, hover fills wash; the active item fills wash with a 2px mandatory bar on its left edge. An ink HX monogram block tops the rail. A toggle at the foot expands it to 220px with labels. Agent runs carries a small safety-yellow count of pending approvals, with a screen-reader status.
- **Mobile tab bar:** icon over a 12px label; the active tab gets a 2px mandatory top border and semibold label.
- **Page filter tabs:** mono `All`, `p.1`, `p.2` tabs at least 2.75rem square; the current one inverts to an ink fill with white bold text.

### Tables and ruled lists
- Rows divided by 1px rule, framed top and bottom; no outer box. Header row is 13px semibold muted.
- Numbers right-aligned in tabular figures; the code column is mono, semibold, mandatory blue and links to the detail.
- Row hover fills wash. A targeted chunk row (by URL hash) also fills wash.

### DEMO plate and avatar
- **DEMO plate:** mono 12px bold, slight tracking, 1px ink border, no fill. Marks the shared demo workspace in the top bar.
- **Avatar:** 2rem square ink-framed box with two mono bold initials. The account button's accessible name starts with the visible initials: "<initials>, Account: <name>".

### Dialogs, menus, tooltips
- **Confirm dialog:** white panel, hairline border, 24px padding, ink scrim at 40%. Cancel reads as what you keep ("Keep it"); the destructive action names the object ("Delete document").
- **Menu:** white panel, hairline border, 2px corners, flat; wash on the focused item.
- **Tooltip:** ink fill, white 13px text, no fade.

### States
- **Loading:** skeleton blocks shaped like the final layout, wash-filled and blinking in steps; after 1.5s a Running sign says "Waking the database…".
- **Empty:** one plain sentence with the next action, inside a ruled band.
- **Error:** in place, near the cause: a failed sign with the problem detail, a mono reference ID, and a primary "Try again". A 401 adds a "Sign in" link.
- **Not found:** a ruled band on the ground, centred at `max-w-xl`: "Page not found" at title size, one muted sentence, and a mandatory underlined "Back to Chat" link. No shell, no illustration.
- **Disclosure:** `<details>` rows open with a lucide ChevronRight in muted ink that rotates 90° when open; the native marker is hidden. Used by the evaluation case list and the work-item inspector.

### Chat
- **Thread:** a `role=log` container around an ordered list, capped at 72ch. The question is a log entry, not a bubble: a hairline above, semibold text, left-aligned. The answer is plain body text with mono citation codes inline, then an "Open permit" link to the run that wrote it. While a run works, a running sign names the phase ("Searching the knowledge base…"). While a write waits at the gate, the thread shows the Needs approval sign with "Waiting for sign-off · RUN-xxxx".
- **Citation code:** mono 12px in a 1px mandatory frame; hover inverts to a mandatory fill with white text in one step, never the two-step snap, so no frame shows mismatched ink and fill. It opens the citation viewer, a right sheet up to 480px that marks the cited passage with mandatory rules above and below on a wash fill, links to its anchor in Knowledge, and returns focus to the code on close.
- **Composer:** a labelled textarea with a square send button; Enter sends, Shift+Enter breaks a line. A counter appears from 3600 of 4000 characters. While disabled it says why ("Waiting for the agent", "Decide the pending approval first").
- **Notices:** ruled lines with a sign: connection lost (running), failures (failed), "Already decided: Approved" after a decision made elsewhere.

### Permit
- **Panel:** header "Permit" plus the mono run code and the run's sign, then numbered sections: 1 Budget, 2 Work items, 3 Sign-off (only while a gate is open).
- **Budget strip:** two fixed-length bars, Iterations and Tokens. The used figure is 24px semibold tabular, the limit small and muted after a slash; the fill turns prohibition red at the cap and never overflows. A stored run shows "Iterations n · Tokens n" and says limits are shown on live runs.
- **Work item:** mono "RUN-0034 #1", the tool name in mono semibold, its sign (Read, Needs approval, Approved, Failed), the result preview, the latency in tabular figures, and a closed "Arguments / Result" inspector (chevron disclosure, 12px muted summary) with mono JSON.
- **Approval gate:** a 2px ink frame between two yellow-black barrier bands. The heading "Approval needed · step n" takes focus. The ticket fields read as a labelled list (Title, Description, Category, Priority, Order in mono), enums in sentence case; JSON stays in the inspector. An optional note (500 characters), then "Approve ticket" (primary) and "Reject ticket" (outline).
- **Runs table:** code, status, request, tools, tokens, latency, started; status tabs (All, Running, Needs approval, Completed, Failed, Rejected) and, for admins, Everyone / Mine.

### Dashboard and evaluations
- **Metric figure:** a small muted label above a 36px bold tabular value, no tile or border; "—" when there is no value. A delta reads "+0.04 better" in ink or "−0.03 worse" in prohibition red: the word carries the direction, never colour alone.
- **Runs chart:** ink bars per hour or day on a hairline ink baseline, the failed share at the base of each bar in prohibition red, a legend (Runs, Failed), max and zero tick labels in tabular 11px, and an SVG title on each full-height slot for hover. A table twin is in the DOM (screen-reader only) and a "Show table" button swaps it in.
- **Range tabs:** 24h / 7d / 30d as links in a 1px rule frame; the current one is an ink fill with surface text.
- **Evaluation scoreboard:** a table, one row per measured metric (retrieval, then answer, then agent): this run in 18px bold tabular, the baseline, and the change as "+0.05 up" or "−0.02 down" (down in prohibition red). Without a baseline it says "No baseline yet" and drops both columns.
- **Delta chart:** a dumbbell per metric on one shared 0–1 axis: hollow ring for the baseline, solid ink dot for this run, an ink bar between them that turns prohibition red when the run is worse. Decorative; the scoreboard is its table.
- **Case list:** a ruled list of chevron `<details>` rows (case id in mono, category, key metric, Passed/Failed sign) that open to expected against retrieved or cited sources, the tools chosen, the answer and the judge's rationale; a "Failed only" toggle (aria-pressed).
- **Forbidden:** a ruled alert with a 20px Rejected sign "Admins only.", one muted sentence, and a "Back to Chat" link.

### Settings and quota
- **Settings:** numbered sections 1 Profile, 2 Password, 3 AI (admins) on hairlines. Email and role are a labelled list; the name is the only field. "Saved" and "Password changed. Other sessions were signed out." confirm with the Approved sign. Demo accounts see "The demo account can't be changed." in place of each form. The AI section is a providers table (model in mono, circuit as Closed (Ready sign) or Open (Failed sign), quota) and labelled mono lists for retrieval and limits; it never shows a key.
- **Quota meter:** top bar, from 768px: "Runs today n/limit" in 12px tabular with a 64px fixed-length bar, ink fill; at the cap, or when every model is down, the Failed sign "Live quota used up" and a prohibition fill.
- **Replay banner:** in the chat under the thread when the live quota is spent: the Failed sign with "The free model quota is used up for today. Replay a recorded run to see how the agent works.", then each recorded run as a full-width ruled button (mono code, then the question).
- **Recorded run plate:** a 1px ink frame around "RECORDED RUN" in 11px mono bold caps. It sits in the permit header and above the replayed question in the thread, everywhere replayed content shows.

## Do's and Don'ts

### Do:
- **Do** pair every status with an ISO sign shape and a written label.
- **Do** keep mandatory blue for actions, links, focus and the current location.
- **Do** set reference codes, page markers and request IDs in Overpass Mono, and make codes link to what they name.
- **Do** separate content with 1px rules and the ground / surface / wash tone steps.
- **Do** keep every control at least 44px in both dimensions.
- **Do** snap state changes with the 90ms `steps(2, end)` transition and remove it under `prefers-reduced-motion`; swap foreground and background in one step when a control inverts.
- **Do** set important counts large, bold and tabular with a small muted label above.

### Don't:
- **Don't** use drop shadows, glows, gradients, or blur on any surface.
- **Don't** round anything past 2px.
- **Don't** use safety yellow anywhere except an approval gate.
- **Don't** wrap content in bordered or filled cards; use ruled rows.
- **Don't** ease or fade state changes.
- **Don't** convey status by colour alone.
- **Don't** set text below 12px.
- **Don't** present chat as bubbles with the trace hidden in a drawer, or use sparkle icons or "AI" gradient styling.
