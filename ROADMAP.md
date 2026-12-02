# Roadmap

Committed public work. Each item closes in the release that ships it. None of these items changes
a rating rule without a stated mechanism and separately validated observations.

- **R1** Extend dated forensic evidence in the deep-dive JSON: accruals, share-based compensation and the net-income versus cash-flow gap, each with its filing date and unit, beside the existing share-growth figure. Done when: a real deep-dive run reports all three fields, or marks each unavailable with its reason.
- **R2** Implement the EDGAR Form 4 insider mode (`settings /sources/insider` set to `edgar`) with verified direction across ordinary and derivative transactions, gifts and amendments; OpenInsider stays the default until then. Done when: a real run with `/sources/insider` set to `edgar` returns direction-labeled transactions and the field description in `config.schema.json` no longer calls the mode unimplemented.
- **R3** Record each event catalyst's mechanism, trigger date and time remaining as verified fields. The catalyst margin-of-safety waiver stays frozen until these fields and per-category evidence exist. Done when: a real `events` run writes the three fields for every verified catalyst.
- **R4** Date every gold cohort in `_recall.py` and extend cohorts beyond the current four themes; review sector-specific Gate 1 rules for financial-adjacent, biotechnology and overlapping energy classifications. Done when: each gold cohort carries its as-of date and a theme run's recall report prints that date beside discovery recall, final recall and the stage breakdown.
- **R5** Audit fiscal-year labels and liquidity provenance end to end, and keep one artifact identity bound from theme fit through deep dive to finalization. Done when: a real theme run's finalized ranking traces every row to the selected filing and liquidity source it used.
- **R6** Report matured verdict outcomes with sample composition (theme, rating and horizon) and uncertainty intervals beside the existing coverage counts. Done when: `track_forward.py --scorecard` on a ledger with matured verdicts prints composition and an interval for each calibration figure.
