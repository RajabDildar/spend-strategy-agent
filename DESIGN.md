---
name: Spend Strategy Agent
description: Light-only Swiss proof-sheet design system for verified, cutoff-enforced ad budget allocation.
colors:
  studio-cobalt: "#1D4ED8"
  studio-cobalt-hover: "#1E40AF"
  cobalt-wash: "#EFF4FF"
  cobalt-rule: "#BFDBFE"
  studio-paper: "#F8F8F6"
  sheet-white: "#FFFFFF"
  stone-surface: "#F2F2EE"
  stone-muted: "#EBEBE5"
  hairline-rule: "#E5E5E0"
  control-border: "#CFCFC7"
  carbon-ink: "#141619"
  graphite-ink: "#4E5561"
  slate-muted-ink: "#68707D"
  pass-emerald: "#047857"
  pass-tint: "#ECFDF5"
  pass-rule: "#A7F3D0"
  warn-ochre: "#B45309"
  warn-tint: "#FFFBEB"
  warn-rule: "#FDE68A"
  fail-crimson: "#B91C1C"
  fail-tint: "#FEF2F2"
  fail-rule: "#FECACA"
  info-teal: "#0F766E"
  info-tint: "#F0FDFA"
  info-rule: "#99F6E4"
typography:
  display:
    fontFamily: "Geist, system-ui, -apple-system, BlinkMacSystemFont, \"Segoe UI\", sans-serif"
    fontSize: "1.75rem"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "-0.025em"
    fontFeature: "\"cv02\", \"cv03\", \"cv04\", \"cv11\""
  headline:
    fontFamily: "Geist, system-ui, -apple-system, BlinkMacSystemFont, \"Segoe UI\", sans-serif"
    fontSize: "1.25rem"
    fontWeight: 600
    lineHeight: 1.4
    letterSpacing: "-0.025em"
    fontFeature: "\"cv02\", \"cv03\", \"cv04\", \"cv11\""
  title:
    fontFamily: "Geist, system-ui, -apple-system, BlinkMacSystemFont, \"Segoe UI\", sans-serif"
    fontSize: "0.875rem"
    fontWeight: 600
    lineHeight: 1.43
    letterSpacing: "-0.025em"
    fontFeature: "\"cv02\", \"cv03\", \"cv04\", \"cv11\""
  body:
    fontFamily: "Geist, system-ui, -apple-system, BlinkMacSystemFont, \"Segoe UI\", sans-serif"
    fontSize: "0.75rem"
    fontWeight: 400
    lineHeight: 1.625
    letterSpacing: "0em"
    fontFeature: "\"cv02\", \"cv03\", \"cv04\", \"cv11\""
  label:
    fontFamily: "Geist, system-ui, -apple-system, BlinkMacSystemFont, \"Segoe UI\", sans-serif"
    fontSize: "0.6875rem"
    fontWeight: 500
    lineHeight: 1.35
    letterSpacing: "0.025em"
    fontFeature: "\"cv02\", \"cv03\", \"cv04\", \"cv11\""
  mono:
    fontFamily: "Geist Mono, ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"
    fontSize: "0.75rem"
    fontWeight: 600
    lineHeight: 1.33
    letterSpacing: "0em"
    fontFeature: "\"tnum\""
rounded:
  none: "0px"
  sm: "4px"
  md: "6px"
  lg: "8px"
  xl: "12px"
  full: "9999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "20px"
  2xl: "24px"
  section: "32px"
components:
  button-primary:
    backgroundColor: "{colors.studio-cobalt}"
    textColor: "{colors.sheet-white}"
    typography: "{typography.body}"
    rounded: "{rounded.lg}"
    padding: "8px 16px"
  button-primary-hover:
    backgroundColor: "{colors.studio-cobalt-hover}"
  button-secondary:
    backgroundColor: "{colors.sheet-white}"
    textColor: "{colors.carbon-ink}"
    typography: "{typography.body}"
    rounded: "{rounded.lg}"
    padding: "6px 12px"
  button-secondary-hover:
    backgroundColor: "{colors.stone-surface}"
  button-compact:
    backgroundColor: "{colors.sheet-white}"
    textColor: "{colors.carbon-ink}"
    typography: "{typography.body}"
    rounded: "{rounded.md}"
    padding: "4px 10px"
  button-compact-hover:
    backgroundColor: "{colors.cobalt-wash}"
    textColor: "{colors.studio-cobalt}"
  nav-link:
    backgroundColor: "transparent"
    textColor: "{colors.graphite-ink}"
    typography: "{typography.body}"
    rounded: "{rounded.md}"
    padding: "6px 12px"
  nav-link-active:
    backgroundColor: "{colors.cobalt-wash}"
    textColor: "{colors.studio-cobalt}"
  input-field:
    backgroundColor: "{colors.sheet-white}"
    textColor: "{colors.carbon-ink}"
    typography: "{typography.body}"
    rounded: "{rounded.md}"
    padding: "6px 10px"
  sheet-card:
    backgroundColor: "{colors.sheet-white}"
    textColor: "{colors.carbon-ink}"
    rounded: "{rounded.xl}"
    padding: "20px"
  pill-pass:
    backgroundColor: "{colors.pass-tint}"
    textColor: "{colors.pass-emerald}"
    typography: "{typography.label}"
    rounded: "{rounded.full}"
    padding: "2px 10px"
  pill-warn:
    backgroundColor: "{colors.warn-tint}"
    textColor: "{colors.warn-ochre}"
    typography: "{typography.label}"
    rounded: "{rounded.full}"
    padding: "2px 10px"
  pill-fail:
    backgroundColor: "{colors.fail-tint}"
    textColor: "{colors.fail-crimson}"
    typography: "{typography.label}"
    rounded: "{rounded.full}"
    padding: "2px 10px"
  stamp-ineligible:
    backgroundColor: "{colors.fail-tint}"
    textColor: "{colors.fail-crimson}"
    typography: "{typography.mono}"
    rounded: "{rounded.none}"
    padding: "2px 6px"
  cutoff-slider-thumb:
    backgroundColor: "{colors.studio-cobalt}"
    rounded: "{rounded.full}"
    height: "18px"
    width: "18px"
  cutoff-slider-thumb-hover:
    backgroundColor: "{colors.studio-cobalt-hover}"
---

# Design System: Spend Strategy Agent

## Overview
**Creative North Star: "The Swiss Proof Sheet"**

Spend Strategy Agent presents campaign budgets, cutoff dates (`as_of`), and deterministic guardrail audits like an editorial studio proof sheet resting on bright uncoated paper. Instead of dark-slate dashboards or decorative SaaS card stacks, the interface builds structural rhythm from warm paper grounds, crisp white work sheets, and continuous hairline rules that frame numbers and citations with clerical precision.

Every visual decision serves scanability under dense marketing telemetry. Carbon ink prose and tabular monospace figures anchor dollar pools, pooled metric counts, and source citations, while a restrained single accent (`Studio Cobalt`) directs attention strictly to active navigation, primary agent execution, and the interactive temporal cutoff playhead. Semantic emerald, ochre, crimson, and teal appear solely to communicate deterministic verification, pending observation windows, or rule failures—always reinforced with an icon and concise text label.

Confirmed visual rejections include dark-mode themes or theme toggles, floating shadow-stacked bento cards, decorative progress bars on KPI scorecards, promotional hero chrome, and tinted color overlays over ad creative previews.

**Key Characteristics:**
- Light-only studio paper palette anchored by `1px` hairline structural rules (`#E5E5E0`) instead of heavy elevation shadows.
- Self-hosted variable `Geist` sans-serif paired with tabular `Geist Mono` (`tabular-nums`) for aligned dollar amounts, ISO dates, pooled counts, and `source_id` citations.
- Single `Studio Cobalt` primary action accent reserved for navigation focus, execution triggers, clickable case identifiers, and temporal slider scrubbing.
- Deterministic semantic pill triplets (`Pass`, `Warn`, `Fail`, `Info`) combining soft tinted backgrounds, `1px` rules, vector icons, and plain-English status text.
- Sharp square-cornered (`0px`) stamped `INELIGIBLE` tags and untinted creative media stages that preserve visual audit fidelity.

## Colors
A strictly light-only neutral paper-and-ink foundation anchored by a single `Studio Cobalt` action accent and four matched semantic state families.

### Primary
- **Studio Cobalt** (`#1D4ED8`, `--accent-primary`): Primary CTA button fills (`Run Spend Agent`, `Run LLM Judge Audit`), active workbench tab underline and label, clickable case and ad identifiers, active date chip fills, chart bar fills, and the `2px` keyboard `:focus-visible` ring.
- **Studio Cobalt Hover** (`#1E40AF`, `--accent-primary-hover`): Hover background fill for primary CTA buttons and the temporal cutoff slider thumb.
- **Cobalt Wash** (`#EFF4FF`, `--accent-tint`): Active header navigation item fill, `Verified` / `Projected` / `Live check` badge fills, `StatusFlipBadge` highlight, flipped placement row background wash, and hover tint on compact `Inspect` and quick-feedback buttons.
- **Cobalt Rule** (`#BFDBFE`, `--accent-border`): Hairline border framing `Cobalt Wash` pills, flip tags, and live-tool badges.

### Neutral
- **Studio Paper** (`#F8F8F6`, `--bg-canvas`): Global viewport canvas (`html`, `body`) establishing a warm uncoated paper desk behind white work sheets.
- **Sheet White** (`#FFFFFF`, `--bg-surface`): Primary surface for proof-sheet sections, data tables, form inputs, secondary buttons, Recharts tooltips, and the HITL modal dialog (`bg-white/95` on the sticky header).
- **Stone Surface** (`#F2F2EE`, `--bg-subtle`): Subtle recessed bands for filter toolbars, table headers, summary strips, citation margins, inactive chips, and untinted image frames.
- **Stone Muted** (`#EBEBE5`, `--bg-muted`): Unfilled track background behind the temporal cutoff ruler playhead.
- **Hairline Rule** (`#E5E5E0`, `--border-hairline`): Universal `1px` structural border, horizontal/vertical grid divider (`divide-x` / `divide-y`), and Recharts grid/axis stroke.
- **Control Border** (`#CFCFC7`, `--border-strong`): Higher-contrast `1px` stroke on interactive inputs, `<select>` menus, secondary buttons, dashed empty-state dropzones, and the brand mark frame.
- **Carbon Ink** (`#141619`, `--ink-primary`): Primary headings, body values, case questions, active control labels, and the inverted brand icon mark and case ID badge background.
- **Graphite Ink** (`#4E5561`, `--ink-secondary`): Secondary prose, campaign brief text, rationale paragraphs, inactive nav/tab labels, and chart category labels.
- **Slate Muted Ink** (`#68707D`, `--ink-muted`): Field captions, table column headers, due dates, pagination metadata, and Recharts axis tick labels.

### Semantic States
- **Pass Emerald** (`#047857`, `--state-pass-fg`), **Pass Tint** (`#ECFDF5`, `--state-pass-bg`), **Pass Rule** (`#A7F3D0`, `--state-pass-border`): `Settled`, `Audited`, `Pass`, `Reconciles`, `Cached`, `Healthy API` dot, and `Approve & Save Trace` confirmation triggers.
- **Warn Ochre** (`#B45309`, `--state-warn-fg`), **Warn Tint** (`#FFFBEB`, `--state-warn-bg`), **Warn Rule** (`#FDE68A`, `--state-warn-border`): `Pending` / `Partial Window` / `Unsettled` metrics, HITL approval-gate banners, rate-limit notices, `Warning` verdicts, and `Peer` creative badges.
- **Fail Crimson** (`#B91C1C`, `--state-fail-fg`), **Fail Tint** (`#FEF2F2`, `--state-fail-bg`), **Fail Rule** (`#FECACA`, `--state-fail-border`): `Fail` / `Needs Fix` guardrail badges, `INELIGIBLE` stamped tags, `API Offline` / error alerts, and `Cancel Run` abort actions.
- **Info Teal** (`#0F766E`, `--state-info-fg`), **Info Tint** (`#F0FDFA`, `--state-info-bg`), **Info Rule** (`#99F6E4`, `--state-info-border`): Live tool-call log entries, Proposed A/B Test Feasibility panels, and stacked output-token chart series.

### Named Rules
**The Cobalt Singularity Rule.** Reserve `Studio Cobalt` (`#1D4ED8`) and `Cobalt Wash` (`#EFF4FF`) for primary actions, active tabs/navigation states, clickable identifiers, and active playhead indicators; never repurpose cobalt as a decorative fill or secondary guardrail status.

**The Semantic Triplet Rule.** Pair every semantic foreground (`Pass`, `Warn`, `Fail`, `Info`) with its matched soft tint fill and `1px` rule border, plus an accompanying vector icon and plain-English label so guardrail status never depends on color alone.

**The Untinted Media Frame Rule.** Present creative images and videos inside neutral `Stone Surface` (`#F2F2EE`) or plain video frames with zero colored washes, badges, or gradient scrims overlaid across the asset.

## Typography
**Display / Body / Mono Fonts:** Self-hosted variable `Geist` (`100`–`900`, `cv02`/`cv03`/`cv04`/`cv11` stylistic features, `text-wrap: pretty` on body copy, `text-wrap: balance` on headings) paired with variable `Geist Mono` (`100`–`900`, `tabular-nums`) for all financial values, ISO cutoff dates, identifiers, and evidence references.

### Hierarchy
- **Display** (`600` semibold, `22px` mobile / `28px` desktop, `1.25` line height, `-0.025em` tracking): Overview landing thesis headline (`OverviewExplainer`), setting the editorial proof-sheet hierarchy without marketing bloat.
- **Headline** (`600` semibold, `16px`–`20px`, `1.4`–`1.625` line height): Route title on `/evaluate` (`20px`, `-0.025em` tracking), case decision question on `/cases/[id]` (`16px` mobile / `18px` desktop, `65ch`–`75ch` max measure), approval modal title (`16px`), and KPI scorecard numbers (`18px` `Geist Mono` tabular).
- **Title** (`600` semibold, `14px`, `1.43` line height): Work-sheet section headers, header brand wordmark (`-0.025em` tracking), and overview subcopy (`14px` regular at `640px+`).
- **Body** (`400` regular / `500` medium / `600` semibold, `12px`, `1.33`–`1.625` line height): Dense operations-desk workhorse size across tables, buttons, form controls, filter bars, rationale blocks (`65ch` max measure), and trace feed items.
- **Label** (`500` medium / `600` semibold, `11px`, `1.35` line height): Status pills, field labels, muted metadata, and uppercase table column headers (`0.025em` tracking); compact `10px` micro-tags appear selectively for inline stamps, tab counts, and `source_id` chips.
- **Mono** (`400`–`600`, `11px`–`18px` matching slot, `tabular-nums`): Every dollar figure, percentage, pooled `numerator/denominator` count, token total, ISO `as_of` date, case/ad ID, and `INELIGIBLE` stamp.

### Named Rules
**The Tabular Ledger Rule.** Set every currency amount, percentage, token count, and ISO `as_of` date in `Geist Mono` with `tabular-nums` so columns align strictly vertically and live cutoff scrubbing triggers zero horizontal width shift.

## Layout
A single centered container (`1152px` max width, `16px` horizontal padding on mobile stepping to `24px` at `640px+` and `32px` at `1024px+`, `32px` vertical padding) anchors every route beneath a sticky translucent header (`bg-white/95`, `backdrop-blur-xs`, `1px` bottom `Hairline Rule`, `12px` vertical padding).

Multi-column proof sheets divide internally using flush `1px` horizontal and vertical hairline rules rather than separate gap-separated shadow cards:
- **Overview (`/`):** `32px` vertical section cadence across the 3-step workflow strip (`3` equal columns at `768px+`), 4-card representative scenario row (`2` columns at `640px+`, `4` columns at `1024px+`), and the Case Directory sheet (`25` rows per page).
- **Case Workbench (`/cases/[id]`):** `24px` vertical cadence across the pinned brief sheet (`3`-column flush summary strip at `640px+`), the `TimeTravelSlider` execution ruler, 4 bottom-bordered workspace tabs, `7:5` rationale-to-citation split (`12`-column grid at `1024px+` in `AllocationChart`), and `5:7` media-to-audit split (`12`-column grid at `1024px+` in `CreativeInspector`).
- **Evaluation & Costs (`/evaluate`):** `32px` vertical cadence across the judge configuration sheet (`4`-column grid at `640px+`), `5`-column scorecard ledger (`2` columns at `640px+`, `5` columns at `1024px+`), `2`-column retry and LLM-judge breakdown (`1024px+`), `5:7` model token chart and cost table (`1280px+`), and the per-case verdict ledger.

Responsive breakpoints follow `640px` (`sm`), `768px` (`md`), `1024px` (`lg`), and `1280px` (`xl`), with `scrollbar-gutter: stable` on `html` to prevent layout shift. Below `768px`, multi-column tables (`Case Directory`, `Placement Evidence`, `Model Token Costs`, `Per-Case Verdicts`) collapse cleanly into stacked hairline-divided rows so no primary workflow requires awkward horizontal scrolling. Spacing adheres strictly to a `4px` base cadence (`8px` tight control gaps, `12px` toolbar spacing, `16px` compact padding, `20px` standard sheet padding, `24px` modal and workbench rhythm, `32px` major route sections).

## Elevation & Depth
Visual depth comes from bright tonal paper layering and `1px` `Hairline Rule` (`#E5E5E0`) borders rather than ambient drop shadows. `Sheet White` (`#FFFFFF`) work sheets sit cleanly over `Studio Paper` (`#F8F8F6`), while `Stone Surface` (`#F2F2EE`) and translucent stone washes carve out toolbars, summary strips, and right-rail citation columns on the same plane.

**Shadow Vocabulary:**
- `slider-thumb` (`0 1px 4px rgba(20, 22, 25, 0.25)`): Subtle contact shadow lifting the `18px` circular playhead thumb off the temporal cutoff ruler track (`globals.css`).
- `chart-tooltip` (`0 4px 12px rgba(20, 22, 25, 0.08)`): Soft crisp shadow separating floating Recharts tooltips over white data panels (`AllocationChart.tsx`, `evaluate/page.tsx`).
- `modal-dialog` (`0 20px 25px -5px rgba(0, 0, 0, 0.1), 0 8px 10px -6px rgba(0, 0, 0, 0.1)`): Structural elevation reserved exclusively for the Human-in-the-Loop `ApprovalGateModal` over its dimmed backdrop scrim (`backdrop-blur-[2px]`).

### Named Rules
**The Hairline Partition Rule.** Separate adjacent KPI cells, chart splits, and rationale/citation columns with flush `1px` `Hairline Rule` dividers (`#E5E5E0`) inside a unified `12px`-radius container instead of nesting shadowed cards inside cards.

## Shapes
Corners step cleanly across a six-stop geometric radius hierarchy matched to element scale and role:
- **Sharp Stamp (`0px`):** Reserved strictly for stamped `INELIGIBLE` tags (`font-mono`, `0.05em` uppercase tracking) and inline `source_id` reference chips (`cases/[id]/page.tsx`) so exclusion stamps visually contrast with interactive controls and rounded badges.
- **Small Tag (`4px`):** Case ID header badges, scenario focus labels, video timestamp seek buttons, and inline verifier check chips.
- **Control & Tab (`6px`):** Header navigation links, compact action buttons (`Inspect`, `Previous`, `Next`, `Reset`), toolbar inputs/selects, segmented filter buttons, and `StatusFlipBadge`.
- **Action & Sub-Panel (`8px`):** Primary and secondary buttons, search/filter inputs, stage stepper tiles, inner callouts, and dropzones.
- **Work Sheet (`12px`):** Top-level proof-sheet containers, data table shells, alert banners, and the HITL modal dialog.
- **Pill & Playhead (`9999px`):** Semantic guardrail pills, `BackendStatusBanner` status pill, tab counters, range slider track/thumb, and timeline milestone dots.

Borders pair `1px` `Hairline Rule` (`#E5E5E0`) on structural shells with `1px` `Control Border` (`#CFCFC7`) on interactive controls and dashed upload dropzones. Keyboard navigation applies a uniform `2px` solid `Studio Cobalt` outline with `2px` offset (`:focus-visible`).

## Components

### Action Buttons
Crisp rectangular triggers sized for dense workbench bars, shifting surface tone cleanly on hover without bouncy scale effects.
- **Primary (`Run Spend Agent`, `Run LLM Judge Audit`):** `8px` radius, `Studio Cobalt` (`#1D4ED8`) fill with `Sheet White` semibold `12px` label and `8px 16px` padding; darkens to `Studio Cobalt Hover` (`#1E40AF`) on hover, drops to `50%` opacity with `not-allowed` cursor when disabled, and displays a `2px` cobalt focus ring.
- **Secondary (`Refresh`, `Refresh Audit`, `Inspect Case Behind`, `Choose File`):** `8px` radius, `Sheet White` fill with `1px` `Control Border` (`#CFCFC7`), `Carbon Ink` medium `12px` text, `6px 12px` (`6px 14px` modal) padding; washes to `Stone Surface` (`#F2F2EE`) on hover.
- **Compact (`Inspect`, `Previous`, `Next`, `Reset`):** `6px` radius, `Sheet White` fill, `1px` `Control Border`, `4px 10px` padding; table `Inspect` buttons highlight to `Cobalt Wash` (`#EFF4FF`) with `Studio Cobalt` border and text on hover.
- **Semantic Gate Actions (`Approve & Save Trace`, `Reject with Feedback`, `Cancel Run`):** `8px` radius, `8px 16px` padding using solid emerald/crimson fills with white text or `Warn Tint` with `Warn Rule` border, dimming to `90%` opacity on hover.

### Navigation & Workspace Tabs
Flat, low-chrome navigation bars pairing crisp text active states with subtle numeric counts.
- **Header Nav (`NavLinks`) & Health Pill (`BackendStatusBanner`):** Sticky `Sheet White` (`95%` opacity) header with `1px` bottom `Hairline Rule`; nav links use `6px` radius and `6px 12px` padding, switching to `Cobalt Wash` and `Studio Cobalt` text when active (`aria-current="page"`). Adjacent `API Ready` pill (`9999px` radius, `4px 12px` padding) displays an `8px` semantic status dot and active model name.
- **Workbench Tab Bar (`cases/[id]/page.tsx`):** Horizontal tab strip resting on a `1px` `Hairline Rule` bottom border (`10px 16px` padding, `12px` medium type). Active tabs mark selection with a `2px` `Studio Cobalt` bottom border and cobalt label; inactive tabs hover from `Graphite Ink` to `Carbon Ink`. Numeric tab badges use `9999px` pills in `Stone Surface` or `Cobalt Wash` (`flipped` count).

### Guardrail Pills & Stamped Tags
Icon-paired deterministic badges that make settlement state and policy limits legible at a glance.
- **Semantic Pills (`MetricStatusPill`, `MeetsLimitPill`, `VerdictPill`, `CaseStatusBadge`):** `9999px` pill shape, `2px 8px` or `2px 10px` padding, `11px` medium text with `12px` inline Lucide icon (`CheckCircle2`, `Clock`, `Sparkles`, `AlertTriangle`, `HelpCircle`, `MinusCircle`) inside matched semantic tint/border pairs (`Pass`, `Warn`, `Fail`, `Cobalt`, or neutral `Stone Surface`).
- **State Transition Badge (`StatusFlipBadge`):** `6px` radius, `2px 6px` padding, `10px` semibold `Cobalt Wash` pill showing `From -> To` when scrubbing `as_of` flips a metric status.
- **Stamped Exclusion Tag (`INELIGIBLE`):** `0px` sharp square corners, `Fail Tint` (`#FEF2F2`) fill, `1px` `Fail Rule` (`#FECACA`) border, `2px 6px` padding, `10px` `Geist Mono` semibold uppercase (`0.05em` tracking) in `Fail Crimson` (`#B91C1C`).

### Inputs & Filter Controls
Light, high-contrast form fields that keep tabular numbers and search queries crisp.
- **Text, Search, Date, Number & Select Controls:** `Sheet White` (`#FFFFFF`) fill, `1px` `Control Border` (`#CFCFC7`), `6px` (`px-2.5 py-1.5`) or `8px` (`px-3 py-1.5`) radius, `12px` `Carbon Ink` text (`Geist Mono` `tabular-nums` for dates, budgets, thresholds, and max-trace limits), `Slate Muted Ink` placeholders, `Studio Cobalt` caret, and `2px` cobalt `:focus-visible` outline (`45%`–`50%` opacity when disabled).

### Proof-Sheet Cards & Tables
Bordered `Sheet White` containers (`12px` radius, `1px` `Hairline Rule` border) that partition multi-part evidence cleanly with `1px` internal rules.
- **Scenario & Scorecard Grids (`FeaturedScenarios`, `OverviewExplainer`, `/evaluate` Scorecard):** Flush `divide-x` / `divide-y` grids (`14px`–`20px` cell padding) with hover wash (`Stone Surface` at `70%` opacity) and subtle `2px` arrow nudge on clickable scenario links.
- **Data Tables (`Case Directory`, `Placement Evidence`, `Model Costs`, `Verdicts`):** `11px` medium uppercase (`0.025em` tracking) `Slate Muted Ink` headers on `50%` `Stone Surface` tint, `14px 16px` cell padding, `tabular-nums` monospace metrics, and `40%`–`50%` `Stone Surface` row hover (or `60%` `Cobalt Wash` highlight when a placement flips state).

### Signature Component: Temporal Cutoff Ruler (`TimeTravelSlider`)
An interactive decision-date scrubber allowing media buyers to test temporal isolation (`as_of`) and immediately execute budget runs.
- **Anatomy:** `12px`-radius `Sheet White` panel (`20px` padding) containing a top date-picker & `Reset` bar, a `6px`-high `Stone Muted` (`#EBEBE5`) track dynamically filled with `Studio Cobalt`, an `18px` circular `Studio Cobalt` thumb (`2.5px` white border, `slider-thumb` shadow, `1.1x` hover scale), `10px` color-coded milestone dots along the track axis, clickable milestone chips (`6px` radius, `2px 8px` padding, inverting to solid cobalt when active), and a hairline-separated `What-If Budget` + HITL approval threshold execution footer.

### Signature Component: HITL Approval Gate Modal (`ApprovalGateModal`)
A paused execution review dialog guarding high-spend allocations prior to trace persistence.
- **Anatomy:** Centered `768px` max-width `Sheet White` dialog (`12px` radius, `modal-dialog` shadow) over a `backdrop-blur-[2px]` dimmed overlay, featuring a `Warn Tint` header with icon badge and case/thread tags, trigger reasons, a 4-cell hairline summary strip, proposed allocation guardrail table, quick-feedback chips (`6px` radius), textarea, and `Reject with Feedback` / `Approve & Save Trace` actions.

## Do's and Don'ts

### Do:
- **Do** build on the light-only paper-and-ink hierarchy (`#F8F8F6` canvas, `#FFFFFF` sheets, `#F2F2EE` stone surfaces, `#141619` primary ink) separated by `1px` `Hairline Rule` (`#E5E5E0`) borders.
- **Do** set all currency amounts, ISO `as_of` dates, pooled ratios, token counts, and `source_id` citations in `Geist Mono` with `tabular-nums`.
- **Do** pair every semantic state (`Pass`, `Warn`, `Fail`, `Info`) with its matched tint/border triplet, a crisp inline vector icon, and concise human-readable text.
- **Do** collapse multi-column data tables below `768px` into stacked hairline-divided proof-sheet rows so mobile viewports stay scannable.
- **Do** keep creative image and video stages untinted and free of text or gradient scrims overlaid across the creative preview.
- **Do** preserve the sharp `0px`-radius monospace `INELIGIBLE` stamp and `source_id` reference tags to visually distinguish audit exclusions and citations from `9999px` rounded status pills.

### Don't:
- **Don't** introduce dark mode surfaces, dark-slate cards, or a theme switcher into this light-only operations desk.
- **Don't** stack shadowed cards inside shadowed cards; reserve shadows exclusively for the cutoff slider thumb, floating Recharts tooltips, and the HITL approval dialog.
- **Don't** use `Studio Cobalt` (`#1D4ED8`) for neutral backgrounds or decorative bars; keep it reserved for active navigation, primary CTAs, links, and active playhead indicators.
- **Don't** replace deterministic `Pending` / `Unsettled` guardrail notices with decorative progress bars or color-only dots.
- **Don't** hide `INELIGIBLE` exclusions, pooled `numerator/denominator` evidence counts, or `source_id` references behind hover-only interactions.
