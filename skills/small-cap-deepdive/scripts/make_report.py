"""make_report.py — deterministic report scaffolder (P4 / ergonomics G1, G4).

The report_<ticker>.md deliverable used to be free-hand LLM output written per a prose
runbook step; the 398-file validation run produced ZERO of them (ergonomics G1). This
tool PRE-FILLS report_<ticker>.md deterministically from the deepdive + valuation JSON so
the decision-ready artifact exists regardless of agent diligence, and so the trust-relevant
facts (data_quality flags, buy_ineligible_reasons) are surfaced at the TOP of the report
instead of buried in §8 (ergonomics G4 — "every v0.2.0 BUY was a data artifact").

Two things make it machine-trustworthy:
  1. A FENCED FRONT-MATTER RATING CONTRACT (```rating ... ```) at the very top: a small
     key:value block (rating / confidence / mos_basis / mos_pct / buy_eligible / ...) that
     rank.py and finalize_run.py parse deterministically instead of regexing free prose
     (the old prose regex failed 5/11 — ergonomics G2).
  2. A DATA-QUALITY TRUST BANNER rendered directly under the rating, listing every
     valuation data_quality flag and every buy_ineligible_reason verbatim. These are the
     most decision-relevant facts (is this MoS real?) and were the least reliably surfaced.

The agent then fills the prose sections (§0–§8) of the scaffold. The front-matter block
and banner are pre-filled from hard data and must not be removed.

Private path setup:
    Initialize a versioned PRIVATE companion with SMALL_CAP_DEEPDIVE_CONFIG.
    Set REPORTS_ROOT to the absolute path returned by _common.reports_dir():
        python -c "import sys; sys.path.insert(0, 'scripts'); from _common import reports_dir; print(reports_dir())"
    The resolver includes SMALLCAP_RUN when set and fails if initialization is missing.

Usage (REPORTS_ROOT is the resolved absolute private path):
    python scripts/make_report.py --json "${REPORTS_ROOT}/deepdive_SYNTA_2000-01-01.json"
    python scripts/make_report.py --json "${REPORTS_ROOT}/deepdive_SYNTA_2000-01-01.json" --out "${REPORTS_ROOT}/report_SYNTA.md"
Output defaults to _common.reports_dir()/report_<ticker>.md; explicit --out also passes
the private-output path check.
"""
from __future__ import annotations
import argparse
import glob
import json
import math
import re
from pathlib import Path
from urllib.parse import quote
import sys

# Add tools dir to path for _common import
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import today, reports_dir, prepare_output

# Sentinel used in the fenced rating block for fields the agent must finalize.
TBD = "TBD"

# English -> canonical Chinese rating label (reports + rank.py + track_forward speak 中文).
_RATING_NORM = {"buy": "买入", "watch": "观察", "hold": "观察",
                "avoid": "避开", "sell": "避开"}


def read_json_utf8(path: str | Path) -> dict:
    """Read a JSON file as UTF-8 (Windows default codepage is GBK; naive opens raise
    UnicodeDecodeError on the utf-8-written deepdive/valuation files — ergonomics G5)."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _fmt(v, suffix: str = "", nd: int = 1) -> str:
    """Format a numeric value, or 'N/A' when null."""
    if v is None:
        return "N/A"
    try:
        return f"{float(v):.{nd}f}{suffix}"
    except (TypeError, ValueError):
        return str(v)


def _fmt_pct_ratio(v, nd: int = 1) -> str:
    """Format a DECIMAL-fraction return (0.34 -> '34.0%') as a percent, or 'N/A' when null.
    signals.py emits price returns as fractions (last/anchor - 1), so they must be ×100 for
    display — distinct from _fmt(...,'%') which appends '%' to an already-percent number."""
    if v is None:
        return "N/A"
    try:
        return f"{float(v) * 100:.{nd}f}%"
    except (TypeError, ValueError):
        return str(v)


_FILING_FLAGS = ('has_going_concern', 'has_material_weakness', 'has_death_spiral')


def _filing_flag(tenk: dict, name: str) -> bool | None:
    """A missing, failed or untyped assessment cannot establish absence of a risk."""
    value = tenk.get(name)
    if tenk.get('available') is True and not tenk.get('error') and type(value) is bool:
        return value
    return None


def _risk_evidence_issues(deep: dict) -> list[str]:
    tenk, derived = deep.get('tenk') or {}, deep.get('derived') or {}
    issues = [name for name in _FILING_FLAGS if _filing_flag(tenk, name) is None]
    if 'concentration_flag' not in derived or derived['concentration_flag'] not in (None, 'watch', 'kill'):
        issues.append('concentration_flag')
    for name in ('fundamental_decline_flag', 'distress_kill'):
        if type(derived.get(name)) is not bool:
            issues.append(name)
    if 'killflag_count' in deep:
        count = deep['killflag_count']
        if type(count) is not int or count < 0:
            issues.append('killflag_count')
    return issues


def _killflag_count(deep: dict) -> int | None:
    """Retain the largest supported count; an incomplete zero remains unknown."""
    tenk, derived = deep.get('tenk') or {}, deep.get('derived') or {}
    observed = sum(_filing_flag(tenk, name) is True for name in _FILING_FLAGS)
    observed += derived.get('concentration_flag') == 'kill'
    observed += derived.get('distress_kill') is True
    explicit = deep.get('killflag_count')
    if type(explicit) is int and explicit >= 0:
        observed = max(observed, explicit)
    return observed if observed or not _risk_evidence_issues(deep) else None


def _display_risk_count(deep: dict) -> str:
    count = _killflag_count(deep)
    return TBD if count is None else str(count)


def _display_filing_flag(tenk: dict, name: str) -> str:
    flag = _filing_flag(tenk, name)
    return 'Unknown (not verified)' if flag is None else str(flag)


def _assessment_items(value) -> list[str]:
    """Retain meaningful reported warnings even when other list members are invalid."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item.strip()]


def _assessment_complete(value) -> bool:
    return isinstance(value, list) and len(_assessment_items(value)) == len(value)


def _selected_mos(val: dict):
    basis = val.get('mos_basis')
    field = {'nav': 'nav_margin_of_safety_pct', 'fcf_cap': 'margin_of_safety_pct'}.get(basis) if isinstance(basis, str) else None
    return val.get(field) if field else None


def _finite_number(value) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _finite_mos(value) -> bool:
    return _finite_number(value) and _finite_number(value * 100)


def collect_trust_flags(deep: dict, val: dict) -> list[str]:
    """Gather every decision-relevant trust flag for the banner, de-duplicated, in a stable
    order: valuation data_quality, then buy_ineligible_reasons, then the discrete derived
    kill/decline flags (concentration, fundamental decline). Verbatim — no paraphrase."""
    flags: list[str] = []
    seen: set[str] = set()

    def _add(label: str) -> None:
        if label and label not in seen:
            seen.add(label)
            flags.append(label)

    der = deep.get("derived", {}) or {}
    for missing in _risk_evidence_issues(deep):
        _add(f'unverified: {missing}')
    if not val:
        _add('unverified: valuation assessment unavailable')
    else:
        if not _assessment_complete(val.get('data_quality')):
            _add('unverified: valuation data-quality assessment')
        if type(val.get('buy_eligible')) is not bool or not _assessment_complete(val.get('buy_ineligible_reasons')):
            _add('unverified: BUY eligibility assessment')
        if not _finite_mos(_selected_mos(val)):
            _add('unverified: selected valuation margin of safety')
    tenk = deep.get('tenk') or {}
    for name in _FILING_FLAGS:
        if _filing_flag(tenk, name) is True:
            _add(f'kill_flag: {name}')
    if der.get('distress_kill') is True:
        _add('kill_flag: distress_kill')
    if _killflag_count(deep):
        _add(f'killflag_count: {_killflag_count(deep)}')
    for f in _assessment_items(val.get("data_quality")):
        _add(f"data_quality: {f}")
    for r in _assessment_items(val.get("buy_ineligible_reasons")):
        _add(f"buy_ineligible: {r}")
    # P3 concentration kill/watch, surface verbatim with its detail.
    cflag = der.get("concentration_flag")
    if cflag in ("kill", "watch"):
        detail = der.get("concentration_detail") or ""
        _add(f"concentration={cflag}: {detail}".rstrip(": ").rstrip())
    # P6 fundamental decline (melting-ice-cube veto).
    if der.get("fundamental_decline_flag"):
        cr = der.get("contamination_ratio")
        _add(f"fundamental_decline: contamination_ratio={_fmt(cr, nd=2)} (latest below trailing avg)")
    return flags


def build_rating_block(deep: dict, val: dict) -> str:
    """The fenced FRONT-MATTER RATING CONTRACT. Machine-parseable; pre-filled from hard data
    where deterministic (mos_basis / mos_pct / buy_eligible / kill-flags / concentration /
    decline), TBD where the agent must decide (rating / confidence / hold_period). rank.py and
    finalize_run.py read THIS block, not the prose."""
    der = deep.get("derived", {}) or {}
    ticker = deep.get("ticker") or val.get("ticker") or "UNKNOWN"

    mos_basis = val.get("mos_basis") or "abstain"
    # MoS shown is the one that matches the basis (fcf MoS for fcf_cap, nav MoS for nav).
    mos_pct = _selected_mos(val)
    # The rating contract converts the valuation ratio to a percentage below.

    buy_eligible = val.get("buy_eligible")
    be_str = "true" if buy_eligible is True else ("false" if buy_eligible is False else TBD)

    lines = [
        "```rating",
        f"ticker: {ticker}",
        f"rating: {TBD}          # 买入 / 观察 / 避开 — agent decides per judgment-rubric BUY trigger",
        f"confidence: {TBD}      # 0-100 integer",
        f"hold_period: {TBD}",
        f"mos_basis: {mos_basis}",
        f"mos_pct: {_mos_field(mos_pct)}",
        f"buy_eligible: {be_str}",
        f"killflag_count: {_display_risk_count(deep)}",
        f"concentration_flag: {der.get('concentration_flag') if der.get('concentration_flag') else 'null'}",
        f"fundamental_decline_flag: {'true' if der.get('fundamental_decline_flag') is True else 'false' if der.get('fundamental_decline_flag') is False else TBD}",
        "```",
    ]
    return "\n".join(lines)


def _mos_field(v) -> str:
    """Render a finite decimal margin-of-safety fraction as a percent value.
    The rating-block contract and its consumers use percentage units.
    """
    if not _finite_mos(v):
        return "null"
    try:
        return f"{float(v) * 100:.1f}"
    except (TypeError, ValueError):
        return "null"


# P-E, a prose `<...>` token (e.g. "<One sentence ...>", "<e.g. ...>") that the agent never
# filled. Non-greedy, no nested '<', so the `,` em-dashes and inline quotes inside a placeholder
# are tolerated. The fenced rating block uses ' # ' comments (not angle brackets) and the trust
# banner has no '<...>', so this NEVER touches the machine-decision layer.
_PLACEHOLDER_RE = re.compile(r"<[^<>]*>")
_PLACEHOLDER_FILLER = "_(待补)_"  # neutral "to be filled" marker, never a literal <...> token


def strip_placeholders(md: str) -> str:
    """Replace every unfilled prose `<...>` placeholder with a neutral '_(待补)_' marker so a PM
    never reads a literal angle-bracket template token (P-E), then tidy lines that became just a
    label + marker or an empty list bullet.

    The machine-decision block (fenced ```rating``` contract + DATA-QUALITY TRUST BANNER) carries
    no `<...>` tokens, so it is preserved byte-for-byte. Idempotent: a report with no placeholders
    is returned unchanged.
    """
    out_lines: list[str] = []
    for line in md.splitlines():
        new = _PLACEHOLDER_RE.sub(_PLACEHOLDER_FILLER, line)
        # A bullet/line that is now ONLY the filler (the entire content was a placeholder) is
        # noise, drop a bare "- _(待补)_" but keep "Label: _(待补)_" (the label is informative).
        stripped = new.strip()
        if stripped in ("- " + _PLACEHOLDER_FILLER, _PLACEHOLDER_FILLER):
            continue
        out_lines.append(new)
    return "\n".join(out_lines)


# ---------------------------------------------------------------------------
# T2 DIAGNOSTIC SIGNALS section (P15/P16/P17 firewall, see THE FIREWALL).
#
# This renders the TOP-LEVEL "signals" namespace (a sibling of "derived", produced by
# signals.py). It is DIAGNOSTIC-ONLY context. The firewall (design §5 Q2): valuation.py,
# buy_eligible, and the BUY trigger NEVER read signals.*, and a PM reading this report must
# not mistake it for a rating driver. So the section is rendered well BELOW the rating contract
# + trust banner, behind its own "---" rule, with an explicit non-rating header and a banner
# that restates "context only, NOT used in the rating".
# ---------------------------------------------------------------------------

# The exact header string is part of the contract: callers assert on it and a PM
# scanning the report keys off it. Keep it verbatim.
SIGNALS_HEADER = "## T2 DIAGNOSTIC SIGNALS (context only — NOT used in the rating)"

_DIVERGENCE_GLOSS = {
    "unpriced_improvement": "fundamentals improving while price flat/down — the diffusion "
                            "thesis (a real change the market has not priced). DIAGNOSTIC "
                            "context for an analyst; it does NOT originate or up-weight a BUY.",
    "melting_ice_cube_priced": "fundamentals declining while price remains elevated; "
                               "diagnostic context only.",
    "aligned": "fundamentals and price moving together — no divergence.",
    "unclear": "insufficient/ambiguous data to label divergence.",
}


def build_signals_section(signals: dict | None) -> str:
    """Render the top-level "signals" namespace as a clearly-labeled, non-rating T2 section.

    Reads ONLY from the passed `signals` dict (deep['signals'], a sibling of 'derived'); it
    never touches valuation or the rating contract — that is the firewall. Always returns a
    section (even when signals is absent/errored) so a PM knows the side-channel state, and
    always carries the explicit "NOT used in the rating" labeling so it cannot be mistaken for
    a driver of the decision block above.
    """
    lines = [
        SIGNALS_HEADER,
        "",
        "> 🧱 **FIREWALL — diagnostic only.** Everything in this section is between-filings T2 "
        "context. It is NEVER read by valuation, by `buy_eligible`, or by the BUY trigger, and "
        "it CANNOT originate or up-weight a rating. The rating/decision block is anchored to T1 "
        "filing-derived valuation + zero kill-flags above; read this section only as labeled "
        "context (it is snapshotted by track_forward for FUTURE per-signal calibration).",
        "",
    ]

    if not signals:
        lines.append("_No signals namespace present on this deepdive "
                     "(side-channel not run or unavailable)._")
        return "\n".join(lines)

    if signals.get("signals_error"):
        lines.append(f"> ⚠️ signals partial — `signals_error`: {signals['signals_error']}")
        lines.append("")

    lines.append(_render_price_divergence(signals.get("price_divergence")))
    lines.append("")
    lines.append(_render_ownership(signals.get("ownership")))

    meta = signals.get("signals_meta") or {}
    if meta:
        srcs = ", ".join(meta.get("sources") or []) or "n/a"
        lines.append("")
        lines.append(f"_Signals meta: diagnostic_only={meta.get('diagnostic_only')}, "
                     f"never_affects_buy={meta.get('never_affects_buy')}. Sources: {srcs}._")
    return "\n".join(lines)


def _render_price_divergence(pd: dict | None) -> str:
    """P16 sub-block: divergence label + 6/12-mo returns + the READ fundamental trajectory."""
    if not pd:
        return "### Price ↔ fundamentals divergence (P16)\n_Unavailable._"
    label = pd.get("divergence_label") or "unclear"
    gloss = _DIVERGENCE_GLOSS.get(label, "")
    ft = pd.get("fundamental_trajectory") or {}
    out = [
        "### Price ↔ fundamentals divergence (P16)",
        f"- **divergence_label: `{label}`** — {gloss}" if gloss
        else f"- **divergence_label: `{label}`**",
        f"- price_return_6m: {_fmt_pct_ratio(pd.get('price_return_6m'))}   "
        f"price_return_12m: {_fmt_pct_ratio(pd.get('price_return_12m'))}   "
        f"(source: {pd.get('price_source') or 'N/A'})",
        f"- fundamental_trajectory (read from filings, not recomputed): "
        f"rev_slope_sign={ft.get('rev_slope_sign')}, "
        f"contamination_ratio={_fmt(ft.get('contamination_ratio'), nd=2)}, "
        f"fundamental_decline_flag={ft.get('fundamental_decline_flag')}",
    ]
    if pd.get("note"):
        out.append(f"- note: {pd['note']}")
    if pd.get("price_error"):
        out.append(f"- ⚠️ price_error: {pd['price_error']}")
    return "\n".join(out)


def _render_ownership(own: dict | None) -> str:
    """P17 sub-block: recent 13D/13G + short interest, staleness ALWAYS labeled."""
    if not own:
        return "### Ownership / positioning (P17)\n_Unavailable._"
    out = ["### Ownership / positioning (P17)"]
    filings = own.get("recent_13d_13g") or []
    count = own.get("recent_13d_13g_count")
    completion = own.get("recent_13d_13g_completion") or {}
    complete = (completion.get("status") == "complete"
                and type(count) is int and count == len(filings))
    window = completion.get("lookback_days", 540)
    if not complete:
        out.append(f"- recent 13D/13G count (subject CIK, last {window} days): "
                   f"null (unavailable; {completion.get('reason') or 'coverage unverified'})")
    if filings:
        label = str(count) if complete else f"{len(filings)} observed; total unavailable"
        out.append(f"- observed recent 13D/13G filings: {label}")
        for f in filings[:8]:
            out.append(f"  - {f.get('file_date', '?')}  {f.get('form', '?')}  "
                       f"— {f.get('filer') or 'unknown filer'}")
        if len(filings) > 8:
            out.append(f"  - …and {len(filings) - 8} more")
    elif complete:
        out.append(f"- recent 13D/13G filings (subject CIK, last {window} days): none found")
    si = own.get("short_interest_pct")
    out.append(f"- short_interest_pct: {_fmt(si, '%') if si is not None else 'null (unavailable)'}"
               f"   short_trend: {own.get('short_trend') or 'null'}")
    out.append(f"- ⏳ staleness: {own.get('staleness_note') or 'unlabeled'}")
    return "\n".join(out)


def build_trust_banner(flags: list[str]) -> str:
    """The DATA-QUALITY TRUST BANNER rendered under the rating. Always present (even when
    clean) so a PM knows the check ran — an empty banner is itself a signal."""
    head = "> ⚠️ **DATA-QUALITY TRUST BANNER** — read before the rating below."
    if not flags:
        return (head + "\n>\n"
                "> No valuation data_quality flags, no BUY-ineligibility reasons, no "
                "concentration/decline kill-flags. MoS inputs are clean.")
    body = "\n".join(f"> - {f}" for f in flags)
    return (head + "\n>\n"
            "> The following risks or incomplete checks must be resolved at the "
            "decision point:\n>\n" + body)


def render_report(deep: dict, val: dict, date: str | None = None) -> str:
    """Compose the full pre-filled report markdown: fenced rating contract + trust banner +
    the §0–§8 template scaffold with hard numbers pre-filled."""
    date = date or today()
    der = deep.get("derived", {}) or {}
    tk = deep.get("tenk", {}) or {}
    ticker = deep.get("ticker") or val.get("ticker") or "UNKNOWN"

    rating_block = build_rating_block(deep, val)
    banner = build_trust_banner(collect_trust_flags(deep, val))
    # FIREWALL: signals is the TOP-LEVEL namespace (sibling of 'derived'), produced by
    # signals.py. We read it here ONLY to render the diagnostic section, never to influence
    # the rating block / banner / any number above. valuation.py never sees it.
    signals_section = build_signals_section(deep.get("signals"))

    rev = der.get("latest_revenue")
    rev_M = round(rev / 1e6, 1) if rev is not None else None
    ni = der.get("latest_net_income")
    ni_M = round(ni / 1e6, 1) if ni is not None else None
    ocf = der.get("latest_ocf")
    ocf_M = round(ocf / 1e6, 1) if ocf is not None else None

    parts = [
        f"# {ticker} Deep Dive — {date} (timestamp-locked)",
        "",
        rating_block,
        "",
        banner,
        "",
        "---",
        "",
        "## 0. One-line thesis + base-rate anchor",
        "<One sentence stating the core thesis.>",
        "Reference class: <specific population>. Base rate: unknown until supported by a cited "
        "population, outcome and time window; label any assumed prior explicitly.",
        "",
        "## 1. Scorecard",
        "",
        "| Dimension | Score (1–5) | Tier | Basis (one line) |",
        "|---|---|---|---|",
        "| 1. Financial quality |  |  | "
        f"latest rev {_fmt(rev_M, 'M')}, NI {_fmt(ni_M, 'M')}, OCF {_fmt(ocf_M, 'M')} |",
        "| 2. Business model / moat |  |  |  |",
        "| 3. Growth / unit economics |  |  | "
        f"rev growth {_fmt(der.get('revenue_growth_pct'), '%')} |",
        "| 4. Management |  |  |  |",
        "| 5. Theme fit / timing |  |  |  |",
        "| 6. Valuation |  |  | "
        f"EV/Sales {_fmt(val.get('ev_sales'), 'x')}, EV/EBITDA {_fmt(val.get('ev_ebitda'), 'x')} |",
        "| 7. Risk / counterargument |  |  |  |",
        "| **Weighted total** | **/35** |  |  |",
        "",
        f"Kill-flag count: {_display_risk_count(deep)} (observed count; see unverified checks above)",
        "",
        "## 2. Bull case (falsifiable)",
        "- Claim: <specific claim>",
        "  Trigger to flip: <if X does not happen by Q__, this argument is falsified>",
        "",
        "## 3. Bear case (falsifiable) + disconfirmation search results",
        "- Claim: <specific claim>",
        "  Trigger to flip: <if X happens by Q__, this argument is falsified>",
        "",
        "Disconfirmation search: [results or \"searched, nothing found\"]",
        "",
        "## 4. Pre-mortem: most likely path to -80%",
        "<Two or three sentences. Assume you are already wrong — what happened?>",
        "",
        "## 5. Kill-flag review",
        f"- has_going_concern: {_display_filing_flag(tk, 'has_going_concern')} — <one line>",
        f"- has_material_weakness: {_display_filing_flag(tk, 'has_material_weakness')} — <one line>",
        f"- has_death_spiral: {_display_filing_flag(tk, 'has_death_spiral')} — <one line>",
        f"- customer_concentration_flag: {der.get('concentration_flag') or 'null'} — "
        f"{der.get('concentration_detail') or '<one line on largest customer/program %>'}",
        "",
        "## 6. Valuation: implied assumptions",
        f"Current EV/Sales: {_fmt(val.get('ev_sales'), 'x')}   "
        f"EV/EBITDA: {_fmt(val.get('ev_ebitda'), 'x')}   Peer median EV/Sales: __x",
        f"EBIT source: {val.get('ebit_source') or 'N/A'}",
        f"Reverse DCF implied growth (Gordon perpetuity): {_fmt_pct_ratio(val.get('reverse_dcf_implied_growth'))}   "
        f"Actual trailing growth: {_fmt(der.get('revenue_growth_pct'), '%')}",
        "Assessment: <credible / stretched / heroic>",
        f"MoS basis: {val.get('mos_basis') or 'abstain'}   "
        # Valuation margins are fractions; render percentage units with an explicit sign.
        f"MoS: {_fmt_pct_ratio(val.get('margin_of_safety_pct'))}   "
        f"[NAV MoS: {_fmt_pct_ratio(val.get('nav_margin_of_safety_pct'))}]   "
        f"data_quality flags: {(', '.join(_assessment_items(val.get('data_quality'))) or 'none') if _assessment_complete(val.get('data_quality')) else 'Unknown (not verified)'}",
        "Catalyst: <one sentence with dated trigger, or \"none\">",
        "BUY trigger fires: <YES — state basis | NO — state which condition fails>",
        "",
        "## 7. Monitor triggers (which 8-Ks / data points change the rating)",
        "- <trigger 1>",
        "- <trigger 2>",
        "",
        "## 8. Known gaps and unverified items",
        "- <data point that could not be obtained, with reason>",
        "- <assumption that is load-bearing but unverified>",
        "",
        # FIREWALL: the T2 diagnostic side-channel is rendered LAST, behind its own rule, far
        # below the rating contract + trust banner, so a PM cannot mistake it for a driver of
        # the decision block. It carries no '<...>' placeholders (strip_placeholders is a no-op
        # on it) and is built purely from the top-level 'signals' namespace.
        "---",
        "",
        signals_section,
        "",
    ]
    # P-E: strip unfilled prose `<...>` placeholders (the machine-decision block has none, so it
    # is preserved). A PM never sees literal template tokens; numbers already pre-filled remain.
    return strip_placeholders("\n".join(parts))


def _load_deep_and_val(deepdive_path: Path) -> tuple[dict, dict]:
    """Load the deepdive JSON and its embedded/sidecar valuation block."""
    deep = read_json_utf8(deepdive_path)
    val = deep.get("valuation") or {}
    if not val:
        # try a sidecar valuation_<ticker>_<date>.json next to the deepdive
        ticker = deep.get("ticker", "")
        sidecars = glob.glob(str(deepdive_path.parent / f"valuation_{ticker}_*.json"))
        if sidecars:
            val = read_json_utf8(sorted(sidecars)[-1])
    return deep, val


def main() -> None:
    ap = argparse.ArgumentParser(
        description="make_report.py — deterministically pre-fill report_<ticker>.md "
                    "(fenced rating contract + data-quality trust banner) from deepdive JSON."
    )
    ap.add_argument("--json", default="",
                    help="path to deepdive_<ticker>_<date>.json (valuation read from its "
                         "embedded 'valuation' block, or a sidecar valuation_*.json)")
    ap.add_argument("--out", default="",
                    help="output path (default: <reports_dir>/report_<ticker>.md)")
    args = ap.parse_args()

    if not args.json:
        ap.error("--json <deepdive_json> is required")

    deepdive_path = Path(args.json)
    if not deepdive_path.exists():
        ap.error(f"deepdive JSON not found: {deepdive_path}")

    deep, val = _load_deep_and_val(deepdive_path)
    ticker = deep.get("ticker") or val.get("ticker") or "UNKNOWN"
    md = render_report(deep, val)

    report_name = 'report_' + quote(str(ticker), safe='-_') + '.md'
    out = prepare_output(Path(args.out) if args.out else (reports_dir() / report_name))
    out.write_text(md, encoding="utf-8")
    print(f"report scaffolded: {out}")


if __name__ == "__main__":
    main()
