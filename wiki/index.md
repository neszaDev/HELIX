# HELIX AI wiki: index

The project's working memory for long-term development. `docs/` holds the specs, decisions and evidence (PRD, ARCHITECTURE, ADR, PROGRESS). This wiki holds what was learned while building on them: how the parts behave, what failed and why, and how to work here without repeating it. The rules for keeping it are in `.claude/CLAUDE.md` under "Wiki".

Read this page first. Then open only the pages your task touches.

| Page | What it answers |
|---|---|
| [codebase-map.md](codebase-map.md) | Where each feature lives, and the path a chat request takes |
| [llm-providers.md](llm-providers.md) | Model slots, breakers, quota, retries, and what Groq's free tier actually does |
| [evaluations.md](evaluations.md) | Suites, commands, scoring rules, and every real-model run so far |
| [dev-loop.md](dev-loop.md) | The gates, how to run the stack and e2e, and the traps that cost time |
| [ui-patterns.md](ui-patterns.md) | Accessibility and layout patterns the UI depends on |
| [devagent.md](devagent.md) | The autonomous development agent: commands, where each part lives, lessons from A0 to A3 |
| [log.md](log.md) | Append-only record of wiki changes |
