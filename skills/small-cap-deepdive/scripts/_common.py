"""Lazy shared configuration and PRIVATE output paths for small-cap tools."""
from __future__ import annotations
from collections.abc import Mapping
import json
import os
from pathlib import Path
import re
import sys
import time
from datetime import datetime, timezone

from _output_paths import prove_output_path, prove_companion_root, prepare_output

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parents[2]


class ConfigNotInitialized(RuntimeError):
    pass


CONFIG_SETUP_HINT = (
    "small-cap-deepdive is UNINITIALIZED. Create an empty PRIVATE repository, clone it, then run "
    "python skills/small-cap-deepdive/scripts/config_cli.py init --config-dir <clone> (CONFIG.md). "
    "Runtime output never falls back to the tool source, cwd or system Temp."
)


_LAYOUT = None
UNBATCHED_RUN = 'unbatched'


def layout():
    """This skill's layout.json bound to its PRIVATE companion (fleet_guards.runtime.layout)."""
    global _LAYOUT
    if _LAYOUT is None:
        try:
            from fleet_guards.runtime import layout as load_layout
        except ImportError as exc:
            raise ImportError('fleet_guards is not installed; run: pip install -e "$(git config --get fleet.guards)"') from exc
        _LAYOUT = load_layout(source_root=_REPO)
    return _LAYOUT


def _layout_error():
    from fleet_guards.runtime import layout_module
    return layout_module().LayoutError


def _companion_root():
    """The companion root the layout resolves (explicit SMALL_CAP_DEEPDIVE_CONFIG, then the sibling)."""
    try:
        companion = layout().companion_root(required=False)
    except _layout_error() as exc:
        raise ConfigNotInitialized(str(exc)) from None
    if companion is None:
        raise ConfigNotInitialized(CONFIG_SETUP_HINT)
    return prove_companion_root(companion)


def node_path(address, **params) -> Path:
    """The companion path of a layout node; raises ConfigNotInitialized without a companion."""
    _companion_root()
    try:
        return layout().path(address, **params)
    except _layout_error() as exc:
        raise ConfigNotInitialized(str(exc)) from None


_CLI: dict = {}
_CONFIG = None


def use_cli(args) -> None:
    """Apply this run's declared flag overrides (argparse defaults must be SUPPRESS)."""
    global _CLI, _CONFIG
    _CLI = dict(vars(args))
    _CONFIG = None


def config():
    """The validated, default-filled configuration (CONFIG.md), loaded once per process."""
    global _CONFIG
    if _CONFIG is None:
        import skill_config
        try:
            _CONFIG = skill_config.load_config(__file__, cli=_CLI)
        except skill_config.ConfigProblem as exc:
            raise ConfigNotInitialized(f'{type(exc).__name__}: {exc}') from None
    return _CONFIG


def setting(pointer: str):
    """One value of config/settings.json by JSON pointer, e.g. setting('/universe/market_cap_max')."""
    import skill_config
    return skill_config.thaw(config().get('settings', pointer))


def load_config() -> dict:
    """The whole effective settings view as a plain dict."""
    return setting('')


class _LazyMapping(Mapping):
    def __init__(self, loader):
        self.loader = loader

    def __getitem__(self, key):
        return self.loader()[key]

    def __iter__(self):
        return iter(self.loader())

    def __len__(self):
        return len(self.loader())


UA = _LazyMapping(lambda: {'User-Agent': setting('/sec/user_agent')})


def output_root() -> Path:
    """Return the absolute PRIVATE runs root (layout node `runs`) without creating directories."""
    return prove_output_path(node_path('runs'))


def validate_run_name(name: str) -> str:
    if not isinstance(name, str) or not name or not name.strip('.'):
        raise ValueError('run name must be a nonempty directory component')
    if name != name.strip() or name.endswith('.') or any(
            char in '/\\:<>"|?*' or ord(char) < 32 or ord(char) == 127 for char in name):
        raise ValueError('run name contains unsafe path syntax or control characters')
    if name.split('.')[0].upper() in {'CON', 'PRN', 'AUX', 'NUL',
                                     *(f'COM{i}' for i in range(1, 10)),
                                     *(f'LPT{i}' for i in range(1, 10))}:
        raise ValueError('reserved run name')
    return name


def reports_dir() -> Path:
    """The active run's folder in the runs node: SMALLCAP_RUN, or the run named unbatched."""
    root = output_root()
    run = os.environ.get('SMALLCAP_RUN', '') or UNBATCHED_RUN
    destination = prove_output_path(root/validate_run_name(run))
    if destination.parent != root or destination.name != run:
        raise ValueError('active run escapes its configured root')
    return destination


def report_path(name) -> Path:
    """A proved, prepared output path directly under the active reports directory."""
    base = reports_dir()
    path = prove_output_path(base/name)
    if not path.is_relative_to(base):
        raise ValueError('default report path escapes the active reports directory')
    return prepare_output(path)


_EDGAR_CACHE_PATHS = None


def init_edgar() -> None:
    global _EDGAR_CACHE_PATHS
    identity = setting('/sec/user_agent')
    _companion_root()
    cache = layout().path('edgar-cache')
    defaults = {
        'EDGAR_LOCAL_DATA_DIR': cache,
        'EDGAR_CACHE_DIR': cache / 'derived',
        'EDGAR_TEST_DIR': cache / 'tests',
    }
    paths = {}
    for name, default in defaults.items():
        selected = Path(os.environ[name]).expanduser() if os.environ.get(name) else default
        if not selected.is_absolute():
            raise ConfigNotInitialized(name + ' must select an absolute cache path')
        selected = selected.resolve()
        if selected.is_relative_to(_REPO):
            raise ConfigNotInitialized(name + ' must be outside the tool source')
        paths[name] = selected
    if 'edgar' in sys.modules and _EDGAR_CACHE_PATHS != paths:
        raise ConfigNotInitialized(
            'EDGAR was loaded before this private cache was selected. '
            'Run this tool in a fresh Python process so its HTTP cache uses the companion.')
    paths['EDGAR_LOCAL_DATA_DIR'].mkdir(parents=True, exist_ok=True)
    # Configure all library storage before import, including inherited stale environments.
    os.environ.update({name: str(path) for name, path in paths.items()})
    from edgar import set_identity
    set_identity(identity)
    _EDGAR_CACHE_PATHS = paths


def edgar_company(*args, **kwargs):
    """Construct a company after selecting the private cache, without eager imports."""
    init_edgar()
    from edgar import Company
    return Company(*args, **kwargs)


def slug(name: str) -> str:
    return re.sub(r"\W+", "_", str(name).lower())[:40].strip("_")

def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")

def http_get(url: str, params: dict | None = None, timeout: int = 25, retries: int = 4) -> requests.Response:
    import requests
    last = None
    for attempt in range(retries):
        last = requests.get(url, headers=UA, params=params, timeout=timeout)
        if last.status_code in (429, 500):
            time.sleep(2 ** attempt * 1.5)
            continue
        return last
    return last


# ---------------------------------------------------------------------------
# Market-cap resolution (P5), decouple mktcap from yfinance.
#
# yfinance market cap is null for a large fraction of small/foreign tickers,
# and the theme path used to DROP those rows (flag_no_mktcap). That silently
# discarded 91-100% of some themes before any gate (synthesis / data_robustness
# F5). The fix: a fallback chain, yfinance -> SEC companyfacts shares x price ,
# and, when mktcap is still genuinely unresolvable, tag band="unknown" and let
# the row FLOW THROUGH the gates (mirroring discover_events.py:_band, which
# already keeps null as "unknown" rather than dropping pre-listing spinoffs).
# ---------------------------------------------------------------------------

_DEI_FACTS = "https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/dei/{concept}.json"
_GAAP_FACTS = "https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/us-gaap/{concept}.json"


def sec_shares_outstanding(cik: str | int | None) -> float | None:
    """Latest reported shares-outstanding for a CIK via SEC companyconcept.

    Free, no-key fallback for market-cap reconstruction when yfinance returns
    null. Fallback chain mirrors deepdive_data._shares_series ordering:
      1. dei:EntityCommonStockSharesOutstanding (cover-page count; most current)
      2. us-gaap:CommonStockSharesOutstanding   (period-end balance-sheet count)
    Returns the value at the latest "end" date, or None on any failure.
    """
    if cik is None or str(cik).strip() in ("", "nan"):
        return None
    cik10 = str(cik).split(".")[0].strip().zfill(10)
    for url in (
        _DEI_FACTS.format(cik=cik10, concept="EntityCommonStockSharesOutstanding"),
        _GAAP_FACTS.format(cik=cik10, concept="CommonStockSharesOutstanding"),
    ):
        try:
            r = http_get(url, timeout=20)
            if r.status_code != 200:
                continue
            units = r.json().get("units", {})
            vals = units.get("shares") or []
            dated = [v for v in vals if v.get("end") and v.get("val") is not None]
            if not dated:
                continue
            latest = max(dated, key=lambda v: v["end"])
            val = float(latest["val"])
            if val > 0:
                return val
        except Exception:
            continue
    return None


def resolve_mktcap(
    yf_mktcap: float | None,
    price: float | None,
    cik: str | int | None,
    shares_fn=sec_shares_outstanding,
) -> tuple[float | None, str]:
    """Resolve market cap via a fallback chain. Returns (mktcap, source).

    source ∈ {"yfinance", "sec_shares_x_price", "unresolved"}.
      1. yfinance marketCap (already-available free source) if positive.
      2. SEC companyfacts shares-outstanding x last price (both must be positive).
      3. unresolved -> (None, "unresolved"); caller tags band="unknown" and flows
         the row through instead of dropping it.
    shares_fn is injectable (avoids a network call).
    """
    if yf_mktcap is not None and yf_mktcap > 0:
        return float(yf_mktcap), "yfinance"
    if price is not None and price > 0:
        shares = shares_fn(cik)
        if shares is not None and shares > 0:
            return float(shares) * float(price), "sec_shares_x_price"
    return None, "unresolved"


def band_for(mktcap: float | None, max_mcap: float | None = None,
             watch_max: float | None = None) -> str:
    """Single source of truth for market-cap band tagging.

    Mirrors discover_events.py:_band so the theme path and event path agree:
      "deep"    = mktcap < max_mcap           → full deep-dive
      "watch"   = max_mcap..watch_max         → surface separately, no deep-dive
      "large"   = > watch_max                 → out of scope, no deep-dive (flag, flow through)
      "unknown" = mktcap missing/unresolvable → process (do NOT drop; flow through gates)

    Previously discover.apply_filters returned band=None for BOTH null mktcap AND
    >watch_max, and null-mktcap rows were dropped (flag_no_mktcap). null now maps
    to "unknown" and flows through; oversize maps to "large" and is flagged, not
    silently conflated with no-data.
    """
    if max_mcap is None:
        max_mcap = setting("/universe/market_cap_max")
    if watch_max is None:
        watch_max = setting("/universe/watch_band_max")
    # None / NaN (mktcap != mktcap) / non-positive => unknown (flow through, not drop).
    if mktcap is None or mktcap != mktcap or mktcap <= 0:
        return "unknown"
    if mktcap < max_mcap:
        return "deep"
    if mktcap < watch_max:
        return "watch"
    return "large"


