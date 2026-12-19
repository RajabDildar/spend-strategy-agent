---
version: 1
slug: "frontend-src-app-page-tsx"
primary_target: "frontend/src/app/page.tsx"
related_targets: ["frontend/src/app/cases/[id]/page.tsx","frontend/src/app/evaluate/page.tsx"]
---

# Spend Strategy Agent — Frontend Surface Brief

- **Scope:** Full frontend redesign across `/`, `/cases/[id]`, and `/evaluate`
- **Mode:** operate
- **Audience:** Performance marketing leads, media buyers, and technical/non-technical reviewers evaluating verified ad budget allocation
- **Job:** Understand what the platform does immediately, pick a representative case, inspect `as_of` cutoff state transitions, run live LangGraph SSE allocation, and audit deterministic/judge evaluation results
- **Constraints:** Preserve FastAPI REST/SSE contracts, read-only SQLite safety, Next.js App Router + Tailwind + Recharts stack; light-only minimal palette (no dark mode toggle)

## Direction contract

- **THESIS:** An editorial studio proof-sheet operations desk where every dollar, cutoff date, and guardrail status is laid out on bright uncoated paper—refusing dark-slate SaaS card clutter and jargon-heavy filter walls.
- **OWN-WORLD:** Warm studio paper ground (`#F8F8F6`), crisp white work sheets (`#FFFFFF`), stone control surfaces (`#F2F2EE`), `1px` hairline structural rules (`#E5E5E0`), carbon ink (`#141619`), Studio Cobalt primary action (`#1D4ED8`), semantic emerald/ochre/crimson badges paired with icons, and `Geist` + tabular `Geist_Mono`.
- **STORY:** First-time visitors grasp the 3-step cutoff-enforced budget workflow in five seconds, jump into a featured case, slide `as_of` to watch metrics flip between `Pending` and `Settled`, stream a verified plan, and review/approve gated spend.
- **FIRST VIEWPORT:** Minimal `60px` light header (`Campaign Cases` / `Evaluation & Costs` + subtle API dot), followed by a crisp plain-English orientation strip, 4 curated starter scenarios, clean single-row filter bar (campaign select, status tabs, search), and hairline-ruled case directory. On `/cases/[id]`, a pinned case summary + `as_of` Temporal Cutoff Ruler sits above 4 focused workspace tabs.
- **FORM:** Candidate #6 (`Swiss Proof Sheet`), position 6 of 7 grounded directions, `seed:0843396773982fbb`. Raises kept: monotonic live readout (`variable-font-specimen`), stamped void/ineligible tags (`vernacular-ephemera-jet-age-ticket-wallet`), `1px` hairline framing & untinted media frame (`design-annual-s-plate-section`), margin-aligned citations (`rw-centre-rail-reference-setting`).
- **FINISH:** "unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance"
