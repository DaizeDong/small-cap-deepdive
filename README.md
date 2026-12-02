# small-cap-deepdive

A Claude Code skill that researches neglected small-cap and microcap US equities from SEC filings:
it builds a candidate universe by theme, ticker or event, screens filing risks mechanically, and
prepares falsifiable company reports for human due diligence.

[![Claude Code Skill](https://img.shields.io/badge/Claude%20Code-Skill-orange?style=flat)](https://docs.anthropic.com/en/docs/claude-code)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Depends](https://img.shields.io/badge/depends-edgartools%20MIT-green?style=flat)](https://github.com/dgunning/edgartools)
[![Built with skill-smith](https://img.shields.io/badge/Built%20with-skill--smith-blueviolet?style=flat)](https://github.com/DaizeDong/skill-smith)

![Workflow](docs/diagrams/workflow-en.png)

## What It Is and Is Not

It is a de-risk scanner with a disciplined judgment layer. Deterministic Python retrieves EDGAR
full-text search, XBRL financials, Form 4 insider trades and disclosure events, applies
kill-flags (going concern, death-spiral convertibles, material weakness, concentration) and
computes valuation and a mechanical `buy_eligible` gate. The model then applies a written rubric
with base rates and forced disconfirmation. Zero buys is a valid result.

It is not large-cap or sell-side coverage, factor or quant screening, a trading signal, or an
execution tool, and its ratings are not a proven predictive edge. The reasons behind this split,
and the alternatives it rejects, are in [PHILOSOPHY.md](PHILOSOPHY.md).

## Install

```
/plugin install github:DaizeDong/small-cap-deepdive
```

Then install the dependencies and create the PRIVATE companion that holds your configuration
and every real run:

```bash
pip install -r requirements.txt
pip install -e "$(git config --get fleet.guards)"   # companion resolver
```

The [configuration reference](skills/small-cap-deepdive/reference/config.md#first-time-setup)
covers the companion, the one required field (`sec_user_agent`, which SEC requires on every
request) and the readiness check.

## Use

```
/small-cap-deepdive theme "railcar leasing"
/small-cap-deepdive ticker <ticker>
/small-cap-deepdive events spinoffs
/small-cap-deepdive rank
```

Natural language works too ("deep-dive this ticker as a small-cap"). Each entry and its
commands are in [SKILL.md](skills/small-cap-deepdive/SKILL.md).

## Limits

- Filing data lags filings by one to four days; yfinance and OpenInsider are free but fragile
  convenience sources. EDGAR Form 4 mode is not implemented.
- Theme Gate 2 and the deep-dive fan-out run through a configured Workflow host; without its
  result those stages stay incomplete.
- Real configuration, reports and the verdict ledger live only in the PRIVATE companion, never
  in this repository; its layout is declared in [storage.contract.json](storage.contract.json).
- Calibration needs matured verdicts; an unscored ledger has unknown calibration.

## Documentation

- [PHILOSOPHY.md](PHILOSOPHY.md)
- [ROADMAP.md](ROADMAP.md)
- [CHANGELOG.md](CHANGELOG.md)

## Acknowledgements and Citation

Built with [skill-smith](https://github.com/DaizeDong/skill-smith) (MIT); small-cap-deepdive keeps its own [LICENSE](LICENSE). To cite small-cap-deepdive, use [CITATION.cff](CITATION.cff) ("Cite this repository" on GitHub).
