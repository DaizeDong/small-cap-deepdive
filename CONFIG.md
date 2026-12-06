# Configuration

Everything small-cap-deepdive reads from its private companion. The schema is [config.schema.json](config.schema.json); the blocks below are generated from it, the storage contract and the migrations, and the prose around them covers workflows.

To upgrade a companion after a release, run `python skills/small-cap-deepdive/scripts/config_cli.py migrate`, read the plan, then rerun it with `--apply` and commit in the companion.

## First Setup

Configuration and every real run live in a PRIVATE Git repository beside this one, never here.
Create an empty private repository and clone it. From the plugin root, run
`python -m pip install -r requirements.txt`. Install the companion resolver from a local
[fleet-guards checkout](https://github.com/DaizeDong/fleet-guards) with
`python -m pip install -e <path-to-fleet-guards>`.
Then initialize the clone, set the one required value and check readiness. `config_cli.py` is the
only writer of configuration; the research scripts only read it, and the file holds overrides
only, so every value left out takes the default listed under Fields. Settings that identify you
(`/sec/user_agent`) can instead come from `SMALLCAP_SEC_USER_AGENT` in the launcher's environment.

<!-- generated:config-setup -->
Discovery: `--config-dir`, then `SMALL_CAP_DEEPDIVE_CONFIG`, then a proven sibling `small-cap-deepdive-config`; `SMALL_CAP_DEEPDIVE_DATA_DIR` is retired and refused.

```bash
python skills/small-cap-deepdive/scripts/config_cli.py init --config-dir <private-clone>
python skills/small-cap-deepdive/scripts/config_cli.py set settings /sec/user_agent <value>
python skills/small-cap-deepdive/scripts/config_cli.py doctor
```
<!-- /generated:config-setup -->

Then run `python skills/small-cap-deepdive/scripts/verify_config.py --json`, which adds the
output root, the shape of the SEC identity and the dependency versions to the doctor's checks.

### Upgrading a Companion

A companion from before schema 1 has a flat `config.json` at its root. `config_cli.py migrate`
prints the plan without values; `migrate --apply --previous-release <installed version>` writes
`config/settings.json` and `.skill-config.json`, removes `config.json` and stages the change for
you to review and commit in the companion. Every path it touches must be committed first.

### Switching Between Configs

`/universe/sic_review_prefixes` and the bands are global. A theme that needs different values
uses a second PRIVATE companion: set `SMALL_CAP_DEEPDIVE_CONFIG` to it, unset
`SMALL_CAP_DEEPDIVE_DATA_DIR`, and run `init --config-dir` there. For one run, the declared
environment variables and flags under Fields override a value without touching the file.

## Documents

<!-- generated:config-documents -->
| Document | Path | Shape | Activity |
|---|---|---|---|
| `settings` | `config/settings.json` | single | always active |
<!-- /generated:config-documents -->

## Fields

<!-- generated:config-fields -->
### `settings`

| Pointer | Type | Default | Scope | Override | Description |
|---|---|---|---|---|---|
| `/sec` | group | always active | | | How requests identify themselves to SEC EDGAR. |
| `/sec/user_agent` | string | required | per-user | `SMALLCAP_SEC_USER_AGENT` | User-Agent sent on every EDGAR request: a name and a contact email. |
| `/universe` | group | always active | | | Market-cap bands, the liquidity floor and the SIC review list that shape every candidate universe. |
| `/universe/market_cap_max` | integer | `2000000000` | shared | `SMALLCAP_MARKET_CAP_MAX`, `--max-mcap` | Deep-dive band ceiling in USD: below it a company is band deep and gets the full deep dive. |
| `/universe/watch_band_max` | integer | `5000000000` | shared | `SMALLCAP_WATCH_BAND_MAX`, `--watch-band-max` | Watch band ceiling in USD: between market_cap_max and this value a company is band watch (theme fit only, no deep dive); above it, band large. |
| `/universe/micro_cap_max` | integer | `500000000` | shared | `SMALLCAP_MICRO_CAP_MAX` | Ceiling in USD that run_theme.py --micro uses in place of market_cap_max. |
| `/universe/min_dollar_vol` | number | `100000` | shared | `SMALLCAP_MIN_DOLLAR_VOL`, `--min-dollar-vol` | Average daily dollar volume below which discover.py drops a company as illiquid. |
| `/universe/sic_review_prefixes` | array of string | `["2833", "2834", "2835", "2836", "38", "80", "737", "6", "5", "3944"]` | shared | `SMALLCAP_SIC_HARD_EXCLUDE` | SIC prefixes that put a company in Gate 1's review tier: it still passes to the Gate 2 theme-fit judge, flagged for review. |
| `/sources` | group | always active | | | Which provider supplies each kind of evidence. |
| `/sources/insider` | string: `"openinsider"`, `"edgar"` | `"openinsider"` | shared | `SMALLCAP_INSIDER_SOURCE` | Insider-trade source for deep dives; edgar (Form 4) is not implemented and reports the evidence as unavailable. |
| `/valuation` | group | always active | | | Assumptions behind the reverse DCF, the NAV band and earnings normalization (reference/valuation.md). |
| `/valuation/wacc` | number | `0.1` | shared | `SMALLCAP_WACC` | Discount rate of the reverse DCF when equity_discount_rate is null. |
| `/valuation/equity_discount_rate` | number or null | `null` | shared |  | Discount rate of the reverse DCF; null means use wacc. |
| `/valuation/cap_rate_low` | number | `0.09` | shared | `SMALLCAP_CAP_RATE_LOW` | Low NAV cap rate, the optimistic end of the equity band. |
| `/valuation/cap_rate_high` | number | `0.12` | shared | `SMALLCAP_CAP_RATE_HIGH` | High NAV cap rate, the conservative end of the equity band. |
| `/valuation/normalize_years` | integer | `5` | shared | `SMALLCAP_NORMALIZE_YEARS` | Trailing years averaged when a cyclical company's earnings are normalized. |
| `/valuation/cyclical_cv_threshold` | number | `0.25` | shared | `SMALLCAP_CYCLICAL_CV_THRESHOLD` | EBITDA coefficient of variation above which a company is treated as cyclical and normalized. |
| `/runtime` | group | always active | | | How this machine runs the pipeline. |
| `/runtime/python_cmd` | string | `"python"` | per-machine | `SMALLCAP_PYTHON_CMD` | Interpreter run_theme.py uses for its discover and cheap-pass stages. |

- `/sec/user_agent`: SEC requires a declared identity and answers 403 to a blank or malformed one. It is personal data, so set it only in the private companion or the launcher's environment; there is no default and an example value is never used. Synthetic example: `"AcmeCorp user1@example.com"`.
- `/universe/sic_review_prefixes`: This is not a kill list (filter_by_sic.sic_classify; SKILL.md, Two-Stage Precision Gate). The list is global: a theme that needs another list uses a separate companion selected with SMALL_CAP_DEEPDIVE_CONFIG. The environment override takes a JSON array.
<!-- /generated:config-fields -->

## Assets

<!-- generated:config-assets -->
No assets are declared.
<!-- /generated:config-assets -->

## Secrets

<!-- generated:config-secrets -->
No secrets are declared.
<!-- /generated:config-secrets -->

## Environment

<!-- generated:config-env -->
| Variable | Type | Description |
|---|---|---|
| `SMALLCAP_RUN` | string | Active run batch created by scripts/new_run.py: the folder of the runs node that every stage writes to; unset means the run named unbatched. |
| `CLAUDE_MACHINE_ID` | string | Names this machine's verdict lane, node verdict-lanes (data/verdicts/lanes/<id>.jsonl). |
| `CLAUDE_MACHINE_ROLE` | string | primary (the default when unset) or secondary; only the primary folds verdict lanes into the full ledger. |
| `EDGAR_LOCAL_DATA_DIR` | string | Absolute edgartools data directory; defaults to the machine-local node edgar-cache. |
| `EDGAR_CACHE_DIR` | string | Absolute edgartools derived cache; defaults to derived/ inside the machine-local node edgar-cache. |
| `EDGAR_TEST_DIR` | string | Absolute edgartools test directory; defaults to tests/ inside the machine-local node edgar-cache. |
<!-- /generated:config-env -->

## Versions

<!-- generated:config-versions -->
- Schema 1 (transform): Adopt config.schema.json: the flat root config.json becomes config/settings.json grouped into sec, universe, sources, valuation and runtime; values copied from the old example template are dropped, and a legacy companion that never set output_dir keeps reports/smallcap.
- Schema 2 (layout): Adopt layout.json: research batches move from data/reports/smallcap to the runs node (data/runs), the verdict ledger, lanes and scorecard to data/verdicts, and the SEC cache to the machine-local root; settings /runtime/output_dir and SMALL_CAP_DEEPDIVE_DATA_DIR are retired because the layout fixes where runs live. A byte-identical imported copy of the ledger and scorecard, the superseded storage receipt, old history bundles and retired source residue are deleted; the companion's Git history keeps them.
<!-- /generated:config-versions -->
