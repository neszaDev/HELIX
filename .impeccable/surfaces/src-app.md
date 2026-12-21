---
version: 1
slug: "src-app"
primary_target: "src/app"
related_targets: []
---

# Surface: HELIX AI app (authenticated workspace)

Scope: every authenticated route in src/app (dashboard, knowledge, chat, agent-runs, evaluations, settings) plus login/register. Mode: Operate.
Audience/job: support agent at a fictional construction-materials retailer answering customers and raising approved tickets; evaluators judging engineering in the first minute.
Proof: the live agent run, inspectable step by step, with a visible approval gate before any write.
Constraints: shadcn/ui standard navigation and controls; WCAG 2.2 AA; state never by colour alone.
Unresolved: fictional company name; marketing overview page (separate Persuade surface, later).

## Direction contract

THESIS: Every agent action is a permit. Reads run under a green safe-condition mark; every write waits behind a signed gate. Refuses the category default of chat bubbles with the trace hidden in a collapsible drawer.

OWN-WORLD: Cool galvanised ground #F2F3F1, ink #16191C, mandatory blue #0B5394 for primary actions, safety yellow #F2C200 only on approval gates (with a black barrier band), safe green #1E7B4A, prohibition red #C1272D. ISO 7010 shapes encode tool class: square = read, triangle = needs approval, circle-slash = denied. Overpass for UI and large tabular numerals; Overpass Mono for codes (RUN-0192 #4, DOC-04 p.3). Numbered permit sections with sign-off boxes; panels without border chrome.

STORY: The agent understands that the assistant shows its work. They trust answers because every claim has a code that jumps to its page, and they approve writes deliberately.

FIRST VIEWPORT: /chat. A 56px nav rail on the left; chat in the centre column with inline citation codes; on the right a 380px live permit with numbered work items (tool, args, result, ms, tokens) and a fixed-length budget strip at the top. A pending ticket write sits at the bottom behind the yellow-black band, with the Approve (blue) and Reject buttons.

FORM: Permit to Work: ISO 7010 signage + permit-to-work form, candidate 6 of 7, seed key 4a097bd0. Raises: fixed-length budget strip (J-card), 90ms steps(2) state snaps with no easing (acetate manual), bidirectional reference codes (event catalog), large tabular numerals without tile chrome (metro).

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
