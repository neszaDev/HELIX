# UI patterns

Sources: `.impeccable/surfaces/src-app.md` and `docs/DESIGN_BRIEF.md` (the direction: read them, never copy them into code), `DESIGN.md`, and the M9 and 2026-12-23 fixes in `docs/PROGRESS.md`. Each pattern below exists because a test or an axe scan caught its absence.

## Tables that stack below md

Used by the agent-runs list (`src/components/agent/RunTable.tsx`) and the run page's model calls (`src/app/(app)/agent-runs/[id]/page.tsx`).

- Below md: `table`/`tbody` become `block`, each `tr` a wrapped flex row, `thead` hidden.
- Cells that carry a unit show it only when stacked: `<span className="md:hidden"> tokens&nbsp;·</span>`.
- Cells that do not name themselves (free text, a status word without context, a bare dash) get a screen-reader label: `<span className="sr-only md:hidden">Request: </span>`. At md and up the header row does that job.
- Do not make a region a tab stop (`tabIndex={0}`) unless it actually scrolls.

## Accessible names

- A link or button whose visible text includes more than its `aria-label` fails axe `label-content-name-mismatch`. The nav rail names links from their content instead: a label span (`sr-only` when the rail is collapsed), a `{" "}` separator, then the badge's `sr-only` "1 pending approval". Result: "Agent runs 1 pending approval".
- The user menu's name starts with the visible initials: "`<initials>`, Account: `<name>`".

## Open states

- Below 1200 px the permit is a bottom sheet, and it opens by itself when a write reaches the approval gate.
- Radix dialogs and sheets set `aria-hidden` on the rest of the page while open.

## Type

- Overpass draws U+00B7 (·) with zero advance, so "a · b" rendered as "a ·b". `src/app/globals.css` declares a `unicode-range: U+00B7` face, "Helix Dot", taken from local system sans faces, at the front of both font stacks. It is a shim, noted in `DESIGN.md`, with a detector ignore scoped to `globals.css`. If no listed system face exists, the dot falls back to zero width.
- Model answers are light markdown: `CitedText` renders `**bold**`, `` `code` `` and "- " list markers; everything else stays escaped text. A marker pair split by a citation code stays raw (noted as a shortcut in `citations.tsx`).

## Copy

- No placeholder codes: a run without a code reads "Waiting for sign-off", not "Waiting for sign-off · this run".
