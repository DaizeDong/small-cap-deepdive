# small-cap-deepdive Design Philosophy

small-cap-deepdive optimizes for research output that a human can check: which companies were
looked at, which filings were read, how each number was computed and which rule produced each
rating. It combines deterministic filing tools with model judgment and gives each a separate job.
These principles define that division; they do not establish predictive performance.

## What It Will Not Trade Away

- A financial value is computed by code from a dated filing, never recalled or recalculated by the
  model.
- Every admitted candidate goes through the same kill-flags, gates, rubric and disconfirmation
  search.
- Missing work stays visible: caps, failed pages, unavailable sources and model abstentions are
  reported, never silently dropped.
- Real configuration, reports and the verdict ledger live only in the PRIVATE companion.

## Boundaries

It researches neglected small-cap and microcap US equities by theme, ticker or structural event and
hands a human ranked candidates and falsifiable reports. It is not large-cap or sell-side coverage,
factor or quant screening, a trading signal or an execution tool. Factor strategies are out of scope
because transaction costs can remove their apparent gross return in exactly the illiquid names this
skill covers. General commercial research goes to market-intel, whose source catalog this skill
reads but never invokes.

## Principles

### Data and Judgment Are Separate Layers

Narrative research that relies on recall or search summaries misses going-concern disclosures,
death-spiral convertibles and internal-control failures. Python retrieves and parses the filings,
computes the financials and the mechanical `buy_eligible` gate, and writes JSON; the judgment layer
applies the rubric to that JSON and never recalculates a value. Scripts output data, never
conclusions. Rejected alternative: letting the model gather and compute in one pass, which makes
every number unauditable.

### A Domain Data Layer, Not Source Routing

Source routing is enough for general commercial research. SEC research also needs filing semantics:
full-text search over-recalls, so each run measures its own retrieval scope and theme fit;
going-concern language can be hypothetical, so a current connected assertion needs the checks in
[mechanical-checks.md](skills/small-cap-deepdive/reference/mechanical-checks.md); Form 4 direction
needs source-specific parsing ([data-sources.md](skills/small-cap-deepdive/reference/data-sources.md)).
The bundled data layer keeps these rules so every judgment uses the same acquisition and
calculation. It does not prove source completeness. Rejected alternative: a thin skill that only
routes to external tools and leaves filing semantics to each run.

### Discipline Over Narrative

The same screening, rubric and disconfirmation procedure applies to every admitted candidate, which
reduces selective reading and the pull of polished investor-relations material. T3 company-sourced
evidence cannot support a BUY. Complete coverage is claimed only with a dated population, retrieval
scope and completion receipts. Zero qualifying candidates is a valid result when reported with its
scope; it does not show that the theme has no opportunity. The rules live in
[judgment-rubric.md](skills/small-cap-deepdive/reference/judgment-rubric.md) and
[disclosure-discipline.md](skills/small-cap-deepdive/reference/disclosure-discipline.md). Rejected
alternative: per-candidate judgment calls on which checks matter, which turns consistency into taste.

### Diagnostics Never Drive the Rating

Trailing free-cash-flow valuation alone cannot tell an improving business from a declining one with
a high historical yield. Two kinds of checks address this. The trajectory veto
(`fundamental_decline_flag`) and the peak-contamination veto can only downgrade BUY to WATCH; they
never create a BUY ([valuation.md](skills/small-cap-deepdive/reference/valuation.md)). The P15 to P17
signals (agent-gathered T2 context, fundamental-versus-price divergence, 13D/13G and short-interest
positioning) live in the top-level `signals` namespace; valuation, `buy_eligible` and the BUY trigger
read none of them, and tracking keeps their snapshots for later per-signal calibration. Rejected
alternative: feeding unvalidated signals into eligibility, which would raise apparent precision
without evidence that they predict returns.

### Each Rule Has One Home

Methodology (kill-flags, score dimensions, evidence tiers, cognitive priors) lives in
`skills/small-cap-deepdive/reference/`, and the rubric owns every rating rule. SKILL.md routes, and
the Workflow scripts tell each agent to follow the rubric references rather than restating them.
Every setting is defined once in [config.schema.json](config.schema.json), with its type, default
and override, and [CONFIG.md](CONFIG.md) is generated from it; where each stored file lives, and
whether it may be rebuilt, lives in [layout.json](layout.json). Rejected
alternative: repeating a rule in every entry point, which creates copies that drift apart.

### Truth Over Persuasion

Every proposed tool, rule or calculation is weighed against one question: does it move the output
closer to truth, or only make the narrative more convincing? A distinct, verifiable observation can
improve the evidence; a more elaborate scoring formula without new evidence only adds apparent
precision. A change that conflicts with these principles is revised, or this file is changed in the
same commit with its reason.
