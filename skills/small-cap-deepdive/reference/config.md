# Configuration

Read this when setting up the skill, switching profiles or changing a `config.json` field.
Every script reads its tuning and the one required EDGAR identity through
`scripts/_common.py:load_config()`.

## Discovery

`load_config()` layers `scripts/config.example.json` defaults, then the selected PRIVATE
`config.json`, then `SMALLCAP_<KEY>` scalar environment overrides (UPPER_SNAKE of the field, for
example `SMALLCAP_MARKET_CAP_MAX=1000000000`). `SMALLCAP_RUN` selects a run batch.

The installed fleet-guards resolver (`fleet_guards.runtime.companion_resolver`) selects one root
for configuration, reports, initialization and tracking, in this order:
`SMALL_CAP_DEEPDIVE_DATA_DIR` (must name the companion's exact `data/` child),
`SMALL_CAP_DEEPDIVE_CONFIG`, then a sibling `small-cap-deepdive-config`. The initializer's
`--out` and the doctor's `--config-dir` override that order for one command. With none present
the skill is uninitialized and writers fail with setup instructions; there is no home-directory
location and no in-repo fallback. Install the resolver with
`pip install -e "$(git config --get fleet.guards)"`.

The selected root must be the exact root of an existing PRIVATE Git worktree; nested profiles
are refused. Relative `output_dir` values resolve inside the companion; absolute paths and
`SMALLCAP_OUTPUT_DIR` pass the same destination checks. Importing a script loads no
configuration and creates no directory.

## Schema

`config.json` is flat. Only `sec_user_agent` is required; every other field defaults from
`scripts/config.example.json`.

| Field | Type | Required | Default | Notes |
|---|---|---|---|---|
| `schema_version` | int | no | `1` | Pins config major version; `verify_config.py` fails if it is not `1`. |
| `sec_user_agent` | string | **yes** (runtime) | none (placeholder in example) | EDGAR `User-Agent`; **PII** = real name + email, e.g. the synthetic `"AcmeCorp user1@example.com"`. Placeholder/empty → 403 from `efts.sec.gov`. `verify_config.py` returns **NOT READY** for a blank or example identity without echoing its value. Fill it privately before live EDGAR use; offline readiness does not establish SEC acceptance. |
| `output_dir` | string | no | `./reports/smallcap` | Report root, relative to the PRIVATE companion by default. `SMALLCAP_RUN` adds a per-run subdir. |
| `market_cap_max` | int | no | `2000000000` | Deep-dive band ceiling (USD). |
| `watch_band_max` | int | no | `5000000000` | Watch band ceiling (USD). |
| `micro_cap_max` | int | no | `500000000` | Micro-cap tag threshold (USD). |
| `min_dollar_vol` | int | no | `100000` | Min avg daily dollar volume liquidity floor. |
| `sic_hard_exclude` | string[] | no | (regulated/biotech/financial SIC list) | SIC prefixes that put a company in Gate 1's **`review` tier**, not a kill-list: a match still passes to Gate 2 (`filter_by_sic.sic_classify`; SKILL.md, Two-Stage Precision Gate). **Global, with no per-theme key.** To run a theme against a different list, point `$SMALL_CAP_DEEPDIVE_CONFIG` at a second config dir (see Switching Between Configs). |
| `python_cmd` | string | no | `python` | Interpreter used for spawned sub-tools. |
| `insider_source` | string | no | `openinsider` | `openinsider` (default). `edgar` Form 4 mode is not implemented. |
| `wacc` | float | no | `0.10` | Reverse-DCF discount rate. |
| `cap_rate_low` | float | no | `0.09` | NAV cap-rate floor. |
| `cap_rate_high` | float | no | `0.12` | NAV cap-rate ceiling. |
| `normalize_years` | int | no | `5` | Earnings-normalization window. |
| `cyclical_cv_threshold` | float | no | `0.25` | Cyclicality CV gate for normalization. |

Optional provider credentials (`finnhub`, `fmp`, `alpha_vantage`) are described in
[data sources](data-sources.md) and are not part of `config.json`. Keep them in the PRIVATE
companion and configure each provider through its own interface; the skill loads no `.env`
file. The `twitterapi.io` credential is reused from the `market-intel` companion.

## Secrets and PII

Configuration and real runtime DATA live only in the versioned PRIVATE companion; commit and
push them there. Writers check each destination by path alone (inside a Git worktree separate
from this source, with no links, reparse points, hardlinks or Git metadata components) and
refuse anything else. Repository visibility is not checked at runtime: this repository's
`.githooks` keep DATA out of the public source, and keeping the companion private is the
owner's job.

## First-Time Setup

Create or clone the PRIVATE companion first; initialization never creates an unmanaged
directory for personal data. From the repository checkout:

```bash
pip install -r requirements.txt
gh repo create small-cap-deepdive-config --private --add-readme
gh repo clone small-cap-deepdive-config ../small-cap-deepdive-config
export SMALL_CAP_DEEPDIVE_CONFIG="$(cd ../small-cap-deepdive-config && pwd -P)"
cd skills/small-cap-deepdive
python scripts/init_config.py
# Edit sec_user_agent in the private config.json, then:
python scripts/verify_config.py --json
```

Existing configuration is kept unless `--force` is given; forced initialization writes the same
template bytes. The JSON doctor returns `ready`, `status`, `resolved_root`, `reports_root` and
named `checks` covering local configuration, destination checks and dependency versions. It
does not claim live SEC, market or model readiness.

## Switching Between Configs

Each profile is a separate PRIVATE worktree root, never a subdirectory of one companion.
Unset `SMALL_CAP_DEEPDIVE_DATA_DIR`, set `SMALL_CAP_DEEPDIVE_CONFIG` to the intended root,
initialize it with `--out`, fill `sec_user_agent` privately and run
`python scripts/verify_config.py --config-dir <root> --json`. `sic_hard_exclude` is global, so a
theme that needs a different list uses its own profile.
