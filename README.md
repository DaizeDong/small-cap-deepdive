# small-cap-deepdive

<!-- generated:languages -->
**English** | [简体中文](README_CN.md)
<!-- /generated:languages -->

A Claude Code skill for investors doing due diligence on US small-cap and microcap stocks from SEC filings.

Start with a ticker to check filing risks. If it passes, the company report covers valuation and
evidence against the investment thesis. For a ranked shortlist, start with a theme, spinoffs or
clusters of insider purchases.

<!-- generated:badges -->
[![Claude Code: Skill](https://img.shields.io/badge/Claude%20Code-Skill-D97757)](https://docs.claude.com/en/docs/claude-code/skills)
[![Version: v3.1.0](https://img.shields.io/badge/Version-v3.1.0-blue)](CHANGELOG.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![Config Schema: v2](https://img.shields.io/badge/Config%20Schema-v2-informational)](CONFIG.md)
[![Depends: edgartools MIT](https://img.shields.io/badge/Depends-edgartools%20MIT-green)](https://github.com/dgunning/edgartools)
[![Built with: skill-smith](https://img.shields.io/badge/Built%20with-skill--smith-blueviolet)](https://github.com/DaizeDong/skill-smith)
<!-- /generated:badges -->

![Workflow](docs/diagrams/workflow-en.png)

## How It Screens Candidates

Python checks filings for going-concern warnings, convertible financing risks, material weaknesses
and customer concentration. It calculates valuation and records which risks block a BUY rating.
For candidates that pass the screen, the agent weighs the evidence against base rates and searches
for facts that would overturn the thesis. A screen can finish with zero BUY ratings.

It is not large-cap or sell-side coverage, factor or quant screening, a trading signal, or an
execution tool, and its ratings are not a proven predictive edge. The reasons behind this split,
and the alternatives it rejects, are in [PHILOSOPHY.md](PHILOSOPHY.md).

## Alternatives

<!-- generated:comparison -->
| Project | Starting Point | Research Output |
|---|---|---|
| **[small-cap-deepdive](skills/small-cap-deepdive/SKILL.md)** | One US small-cap ticker, a theme, spinoffs or clusters of insider purchases | Filing risks and reasons to stop, or a company report with valuation and counterevidence. Scored reports can be ranked. |
| [SEC Diligence](https://github.com/g-denn/sec-diligence#what-makes-it-useful) | An issuer and its SEC identifier (CIK), a filing link or an accession number | A cited ledger that distinguishes disclosed facts, analyst inferences and open questions |
| [sekd](https://github.com/Amezco-Group-LLC/sekd#what-it-does) | A US stock ticker entered in the terminal | A dilution risk report with changes in shares outstanding, shelf registrations and at-the-market offerings |
| [Analyst Kit](https://github.com/mohitjandwani/analyst-kit#whats-inside) | A stock for the single-company workflow or a trend for the thematic investing workflow | An investment thesis, valuation and catalysts for one company, or a map of a theme's value chain and beneficiaries |

Project documentation checked on 2026-12-06.

- Claude Code 2.1.337 installed and enabled the plugin from a local checkout in a fresh configuration. From the repository root, run `claude plugin install small-cap-deepdive --marketplace ./`. (2026-12-06, [marketplace.json](.claude-plugin/marketplace.json))
<!-- /generated:comparison -->

## Install

<!-- generated:install -->
```text
/plugin install small-cap-deepdive --marketplace DaizeDong/small-cap-deepdive
```

```bash
npx skills add DaizeDong/small-cap-deepdive
```
<!-- /generated:install -->

Run the research scripts from a full plugin installation or repository checkout. They load
`layout.json` and `config.schema.json` from its root. If your installer copies only the skill
folder, use the scripts in a full checkout. First-time setup requires Python dependencies,
fleet-guards, a private Git repository for research outputs and an SEC User-Agent.
Follow [First Setup](CONFIG.md#first-setup).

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
  in this repository; its layout is declared in [layout.json](layout.json).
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
