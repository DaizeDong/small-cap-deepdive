# small-cap-deepdive

<!-- generated:languages -->
**English** | [简体中文](README_CN.md)
<!-- /generated:languages -->

A Claude Code skill that researches neglected small-cap and microcap US equities from SEC filings:
it builds a candidate universe by theme, ticker or event, screens filing risks mechanically, and
prepares falsifiable company reports for human due diligence.

<!-- generated:badges -->
[![Claude Code: Skill](https://img.shields.io/badge/Claude%20Code-Skill-D97757)](https://docs.claude.com/en/docs/claude-code/skills)
[![Version: v2.0.1](https://img.shields.io/badge/Version-v2.0.1-blue)](CHANGELOG.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![Config Schema: v1](https://img.shields.io/badge/Config%20Schema-v1-informational)](CONFIG.md)
[![Depends: edgartools MIT](https://img.shields.io/badge/Depends-edgartools%20MIT-green)](https://github.com/dgunning/edgartools)
[![Built with: skill-smith](https://img.shields.io/badge/Built%20with-skill--smith-blueviolet)](https://github.com/DaizeDong/skill-smith)
<!-- /generated:badges -->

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

<!-- generated:install -->
```text
/plugin install github:DaizeDong/small-cap-deepdive
```
<!-- /generated:install -->

Then install the dependencies and create the PRIVATE companion that holds your configuration
and every real run:

```bash
pip install -r requirements.txt
pip install -e "$(git config --get fleet.guards)"   # companion resolver
```

[CONFIG.md](CONFIG.md#first-setup) covers the companion, the one required setting
(`settings /sec/user_agent`, which SEC requires on every request), every optional setting with
its default, and the readiness check.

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

<!-- generated:docs -->
- [CONFIG.md](CONFIG.md)
- [PHILOSOPHY.md](PHILOSOPHY.md)
- [ROADMAP.md](ROADMAP.md)
<!-- /generated:docs -->
- [CHANGELOG.md](CHANGELOG.md)

## Acknowledgements and Citation

Built with [skill-smith](https://github.com/DaizeDong/skill-smith) (MIT); small-cap-deepdive keeps its own [LICENSE](LICENSE). To cite small-cap-deepdive, use [CITATION.cff](CITATION.cff) ("Cite this repository" on GitHub).
