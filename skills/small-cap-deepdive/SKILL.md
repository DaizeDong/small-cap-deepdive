---
name: small-cap-deepdive
description: "Use to research neglected small-cap/microcap US equities by THEME or TICKER: SEC-filing universe, de-risk, falsifiable deep-dive DD, rank. NOT large-cap/quant/trading."
allowed-tools: Read, Glob, Grep, Bash, Agent, Skill, WebSearch, WebFetch
---

# small-cap-deepdive

Research neglected small-cap equities through deterministic SEC retrieval, mechanical risk
checks and evidence-based judgment. Outputs are company reports or ranked candidates for human
due diligence; the user makes the investment decision. Run every command below from this
skill's directory (the one holding this file).

## Invariants

Read [cognitive priors](reference/cognitive-priors.md) before interpreting any output.

1. **Data and judgment are separate.** Python retrieves and parses filings and computes
   financials and mechanical eligibility (`buy_eligible`); the judgment layer applies the rubric
   to that JSON and never recalculates a financial value. Scripts output data, never conclusions
   ([mechanical checks](reference/mechanical-checks.md)).
2. **One procedure for every candidate.** The same kill-flags, gates, rubric and disconfirmation
   search apply to each admitted company. T3 company-sourced evidence cannot support a BUY.
3. **Coverage is stated, never assumed.** Claim complete coverage only with a dated population,
   retrieval scope and completion receipts; keep caps, missing pages, failed stages and model
   abstentions visible. Zero qualifying candidates is a valid result when reported with its
   scope; it does not prove the theme has no opportunity.
4. **Diagnostics never drive the rating.** P15 to P17 signals live in the top-level `signals`
   namespace; valuation, `buy_eligible` and the BUY trigger read none of them
   ([data sources](reference/data-sources.md)). Trajectory and peak-contamination vetoes can only
   downgrade BUY to WATCH ([valuation](reference/valuation.md)).
5. **Each rule has one home.** Methodology lives in `reference/*.md` (the rubric owns every
   rating rule); this file routes. Change a rule in its home. Before adding a rule or tool, ask
   whether it moves output closer to truth or only makes the narrative more convincing.
6. **Low coverage is not undervaluation, and theme popularity is not a return opportunity.**
   Consistent screening is a design objective, not proof of predictive performance.

## Entry Workflows

Research entries (1, 2 and 4) open a batch before the first acquisition call, so one run's
files stay together:

```bash
SMALLCAP_RUN="$(python scripts/new_run.py --label "Synthetic research")" || exit 1
export SMALLCAP_RUN
REPORTS_ROOT="$(python -c 'import sys; sys.path.insert(0, "scripts"); from _common import reports_dir; print(reports_dir())')" || exit 1
export REPORTS_ROOT
```

Without `SMALLCAP_RUN` the unbatched PRIVATE reports root is used. Expand `REPORTS_ROOT` to its
absolute value before handing a path to another agent. Concurrency and SIC sidecar ownership:
[discovery contract](reference/discovery-engine.md#sidecar-isolation).

### Entry 1, `theme <主题>` (Thematic Universe Screen)

**Use when:** you have an investment theme and want a ranked shortlist of small-cap pure-plays.
**Load** [theme-run.md](reference/theme-run.md) for commands, the Workflow host contract and
troubleshooting.

1. `scripts/run_theme.py --theme "<逗号分隔关键词>" --slug <slug>` runs universe enumeration
   (`discover.py`, EDGAR full-text search; the SIC reverse-recall floor is opt-in via
   `discover.py --sic-reverse`), mechanical de-risk (`cheap_pass.py`) and Gate 1 SIC tagging,
   and writes `candidates_<slug>.json` plus `gate2_request.json`. Cheap-pass rejects a connected
   current going-concern and substantial-doubt assertion, two or more kill-flags, a cash-burn
   rejection or a `kill` concentration; a lone death-spiral or material-weakness flag survives
   but blocks BUY.
2. **Gate 2 (mandatory).** Run `workflows/theme-fit-gate.js` through the configured Workflow host
   on every Gate 1 survivor, then ingest with `run_theme.py --gate2-request <request>
   --gate2-result <result>`. Only `misrecall` is dropped.
3. **Deep-dive.** `scripts/deepdive_data.py --candidates <candidates_gate2_survivors.json>`, then
   `--prepare-fanout <survivors> --verdict-date <YYYY-MM-DD>` and run
   `workflows/deepdive-fanout.js` through the host; ingest with `--fanout-request <request>
   --fanout-result <result>`. Each agent applies the [judgment rubric](reference/judgment-rubric.md)
   preamble first. The JavaScript files need host functions; without a host result the stage
   stays incomplete.
4. **Rank.** `scripts/rank.py --slug <slug>`; report gate survival, kill-flag eliminations,
   score distribution, top candidates and explicit coverage gaps.

### Entry 2, `ticker <代码> [--theme X]` (Single-Company Deep-Dive)

**Use when:** you have one ticker and want a falsifiable deep-dive report. **Load**
[single-deepdive.md](reference/single-deepdive.md).

1. **De-risk first.** Save a one-company universe in the run directory and run
   `scripts/cheap_pass.py --universe <path>`. If `rejected` is true, report the reason and stop.
   Exit 2 means partial, unavailable or invalid work: inspect coverage before proceeding.
2. **Data pull.** `scripts/deepdive_data.py --ticker <代码> --cik <verified-CIK>`; standalone
   input stays `unbound_single_input` and partial.
3. **Judgment.** Apply the full rubric. The preamble has four required steps: base rates from
   cognitive priors, a disconfirmation WebSearch, a staleness check, and
   `python scripts/valuation.py --json <deepdive_json> --ticker <代码>` (record `mos_basis`, the
   MoS fields, `buy_eligible` and `buy_ineligible_reasons`). Nothing else runs valuation; a
   rating without it has no margin of safety.
4. **Output.** Dimension scores, evidence tier per claim, kill-flag detail, disconfirmation
   findings and a composite rating with the hard-rule ceilings applied.

### Entry 3, `rank` (Re-Rank Existing Scored Outputs)

**Use when:** scored reports exist and need re-sorting without new discovery or deep-dive.
**Load** [batch-rank.md](reference/batch-rank.md). Run
`scripts/rank.py [--slug <slug>] [--input <dir>] --output <fresh-ranking-name>.md` with a new
basename each time, and report kill-flag eliminations and coverage gaps.

### Entry 4, `events <spinoffs|insider-clusters>` (Event-Driven Discovery)

**Use when:** you want to hunt for mis-priced small-caps via a structural catalyst rather than a
theme keyword.  Two event axes are supported; both are structurally high-precision (no
theme-fit gate needed, form-type enumeration replaces keyword over-recall):

- `spinoffs`, enumerate recent **Form 10-12B / 10-12B/A** registrations (spinoff / carve-out).
  Catalyst: passive index-fund holders of the parent are forced to sell the spun-off child if it
  falls outside their index mandate.  This forced-selling window is the mis-pricing mechanism.

- `insider-clusters`, enumerate recent **cluster open-market insider buys** from
  openinsider.com.  Catalyst: multiple insiders buying at market price within a short window
  is the strongest available management-conviction signal (Form 4, open-market cash only).

**Rationale and honest caveats:** `reference/event-driven.md`.

**Natural-language orchestration:**

1. **Enumerate the event.** Run `scripts/discover_events.py --spinoffs` or
   `scripts/discover_events.py --insider-clusters`.
   Output: `${REPORTS_ROOT}/candidates_event_<mode>_<date>.json`, same shape as
   theme-mode `candidates_<slug>.json`.

2. **Kill-flag scan (mandatory).** Run `scripts/cheap_pass.py --universe <candidates_json>`.
   Kill-flags (`going_concern`, `death_spiral`, `material_weakness`) apply identically to
   event candidates.  A compelling catalyst does not excuse a going-concern filing.

3. **Deep-dive data pull.** Cheap-pass writes `candidates_event_admitted.json` and a receipt binding the event source, every input identity/band and its screening decision. Run `scripts/deepdive_data.py --candidates <run>/candidates_event_admitted.json`. Missing source, identity or kill-scan evidence remains partial; only explicit, observed exclusions resolve an input.
   **Band guard (four explicit bands, C3):**
   - `band="deep"` (mktcap < market_cap_max): **process**, full deep-dive.
   - `band="watch"` (market_cap_max..watch_band_max): **skip**, surfaced separately for human review only; not deep-dived.
   - `band="large"` (> watch_band_max): **skip**, out of scope.
   - `band="unknown"` (mktcap unavailable / pre-listing): **process**, likely a pre-listing spinoff, highest-catalyst cohort; worth the deep-dive.

4. **Rank and rate.** Spawn one Agent per `band="deep"` or `band="unknown"` survivor, applying
   `reference/judgment-rubric.md` in full (including preamble: base-rate anchor +
   disconfirmation search + valuation + MoS check).
   The catalyst field in each record is pre-populated, the rubric's catalyst modifier
   (categories a and b) maps directly to spinoff and insider-cluster events respectively.
   **Catalyst re-verify (mandatory):** the pre-populated `catalyst` field is a
   discovery-stage hint (T2), NOT rubric-compliant evidence.  The agent MUST independently
   verify the forced-trading mechanism + T1 source (EDGAR 10-12B / Form 4) and re-populate
   the rubric catalyst field per `judgment-rubric.md`'s five-requirement checklist.
   **Catalyst MoS-waiver is FROZEN:** even a fully re-verified catalyst yields
   **WATCH-with-catalyst, not BUY**; it does not waive the MoS threshold. A BUY here still
   requires the MoS / NAV path AND `buy_eligible == true`. The freeze is deliberate and lifts only
   once catalyst mechanism-verification and a per-category Brier score exist.
   **No theme-fit gate:** skip Gate 1 (SIC) and Gate 2 (LLM theme-fit), form-type
   precision replaces keyword precision. Event admission still validates source evidence and mandatory cheap-pass outcomes; a discovered record alone does not prove completed screening.

5. **Output.** Ranked shortlist per `scripts/rank.py --slug event_<mode>`.

## Two-Stage Precision Gate (Mandatory in Theme Flow)

Theme runs must complete both stages in order. Gate 1 tags SIC context and forwards every
`keep` and `review` candidate; Gate 2 classifies the selected annual filing's business as
`pure_play`, `partial` or `misrecall`. Only `misrecall` is excluded for theme fit. Stop if a
hard-excluded SIC disappears before Gate 2.

[Discovery engine](reference/discovery-engine.md) owns SIC defaults, the opt-in reverse-recall
union, the 1000-hit FTS cap, sidecar isolation, keyword design and coverage limits. Use the
bound request/host/result sequence in [theme-run.md](reference/theme-run.md); an unbound
classification list does not complete the stage. Ticker and event entries do not use these
theme gates.

## Rating Hard-Rules

> **`reference/judgment-rubric.md` is the single source of truth for every rating rule.** It holds
> the required preamble, the 7-dimension scorecard, the `buy_eligible` mechanical gate, the CORE-4
> PIT distress kill-flag, the three-way `mos_basis` decision tree, the catalyst modifier, the
> 35-row hard-rules table, the evidence tiers, and the report output template. Read it before
> rating anything; do not rate from a summary.

The rating is mechanical: **rating = f(MoS / NAV MoS, kill-flags, hard-ceilings, `buy_eligible`)**.
The 7-dimension scorecard does not by itself produce the rating. Its total is a plain unweighted sum
of the 7 dimension scores (no per-dimension weights exist in the repo), reported as a /35 diagnostic
summary or rescaled 1 to 5 with one decimal, with ties broken by Dimension 1 (financial quality).

## Environment Prerequisites

Follow the [configuration setup](reference/config.md#first-time-setup) before running scripts.
The selected PRIVATE companion must be an existing Git worktree outside this source. Set its
`sec_user_agent`, then run `python scripts/verify_config.py --json`; a blank or example identity
is NOT READY. This checks local prerequisites, not live provider or model availability.
Configuration, reports and tracking use the same resolver; there is no generic `--config` flag.
Companion artifacts and their retention are declared in the repository's `storage.contract.json`.

## Data-Source Reuse

Full routing guide, rate-limit discipline, blind spots, and anti-recursion rule:
`reference/data-sources.md`.

**Key routing decisions summarized:**

- **EDGAR** (EFTS + XBRL + Form 4): primary for all filing-derived data. `edgartools` wrapper
  handles rate discipline. Max 10 req/s, include User-Agent on every request.

- **market-intel catalog (optional read-only reuse):** when installed, read its source catalog
  for qualitative context such as competitor pricing, ticker sentiment, and industry news.
  Discover the available underlying tools in the current session and call them directly.
  Do not invoke `market-intel` as a skill. Record unavailable optional sources.

- **X sentiment:** consult the optional market-intel catalog's X/Twitter shard when available.
  Use a configured source only after checking current capability and credentials; otherwise
  use an available search source and label the coverage limitation. See
  `reference/data-sources.md` for catalog reuse and the no-recursion rule.

- **yfinance / openinsider:** convenience layers for market data and insider trades respectively.
  Both are free but fragile, label sources accordingly in reports.

## Track-Forward Calibration

Record every deep-dive verdict in the initialized PRIVATE companion; `--record` appends to this
machine's lane and any rewrite folds the lanes into the full ledger. Follow
[track-forward.md](reference/track-forward.md) for recording, scoring, scorecards, review
receipts and the IWM benchmark. The resolver must never fall back to this public source.

Score only after each verdict's own horizon matures. The existing minimum of approximately
20 matured verdicts before considering rubric tuning is not evidence of adequate sample
size or predictive performance. Include scored, pending, unavailable and unreviewed coverage;
the full calibration conditions are in the reference.

Final recall and discovery recall measure different losses. Report their scope, historical
eligibility gaps, FTS caps and failed pages. Diagnostic `signals_snapshot` records retain their issuer, verdict
and artifact identities but do not change ratings, probabilities or scoring. Finalization
treats an observed Gate-2 `misrecall` exclusion as resolved; it requires neither manual
re-banding nor `--allow-missing`. Missing work must remain visible.
