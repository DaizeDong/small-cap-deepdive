"""
cheap_pass.py — Stage 0 机械体检 + kill-flag 扫描(无定性叙事)

把发现阶段的小盘候选机械打分,kill-flag>=3 或财务硬伤直接淘汰,把 N 家砍到少数进 deep dive。
体现"agent 优势=规模化机械纪律"(对抗调研结论):不讲故事,只数硬信号。
设计依据:reference/mechanical-checks.md。

数据:SEC EDGAR(companyfacts XBRL + 全文检索 kill-flag) + yfinance(流通股稀释)。
kill-flag(成簇出现≈几乎必暴雷):going concern / material weakness / 重述 /
  death-spiral 可转债(variable conversion) / 审计师更换 / 反向拆股。

Private path setup:
    Initialize a versioned PRIVATE companion with SMALL_CAP_DEEPDIVE_CONFIG.
    Set REPORTS_ROOT to the absolute path returned by _common.reports_dir():
        python -c "import sys; sys.path.insert(0, 'scripts'); from _common import reports_dir; print(reports_dir())"
    The resolver includes SMALLCAP_RUN when set and fails if initialization is missing.

Usage (REPORTS_ROOT is the resolved absolute private path):
    python scripts/cheap_pass.py --universe "${REPORTS_ROOT}/universe_synthetic_2000-01-01.csv" --out-slug synthetic
Output: _common.reports_dir()/cheappass_synthetic_<date>.csv, with its stage receipt.
The universe and its receipt remain in the versioned private companion.
"""
from __future__ import annotations
import argparse
import json
import re
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

# Import _common exports
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (
    init_edgar, report_path, reports_dir, slug, today, setting, use_cli, http_get,
    resolve_mktcap, band_for,  # P5, mktcap fallback + band tagging (resolve ceiling here)
)
from _common import edgar_company as Company
# P3, magnitude-based concentration (extractor + flag composer live in deepdive_data,
# the P3 owner). cheap_pass already reads the 10-K full text in killflag_scan, so we reuse
# the same deterministic extractor on that text to surface the kill-flag BEFORE the expensive
# deepdive, rather than duplicating the regex contract here.
from deepdive_data import _extract_concentration, _concentration_flag
from _filing_disclosures import scan_disclosures
from filter_by_sic import (stage_completion, stage_work, read_stage_receipt,
                           write_stage_receipt, prepare_stage_output)

FACTS = "https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/us-gaap/{concept}.json"

# Going-concern and material-weakness entries use local statement evidence.
# The remaining legacy phrase flags are lexical indicators, not semantic findings.
KILL_PHRASES = {
    "going_concern": "going concern",
    "substantial_doubt": "substantial doubt",       # 比 going concern 更特异
    "material_weakness": "material weakness",
    "death_spiral": "variable conversion",
    "reverse_split": "reverse stock split",
}


def _looks_like_toc(text: str) -> bool:
    """Return True if the first ~200 chars look like a table-of-contents entry.

    TOC lines have few alphabetic chars and are dominated by dots, digits, and
    whitespace (e.g. "Business........ 3" or "Item 1. Business ........... 4").
    Also detects page-number-padded TOC entries common in 20-F filings, where
    each entry ends with large whitespace padding and a page number
    (e.g. "ITEM 4A. UNRESOLVED STAFF COMMENTS                    57").
    Prose sections have many alphabetic chars and few dots/digits.
    Threshold: fewer than 50 alpha chars OR dot/digit fraction > 40%
    OR page-number-padded TOC pattern (3+ spaces followed by digit(s) at line end).
    """
    sample = text[:200]
    alpha = sum(1 for c in sample if c.isalpha())
    dot_digit = sum(1 for c in sample if c in "0123456789.")
    if alpha < 50:
        return True
    if len(sample) > 0 and dot_digit / len(sample) > 0.40:
        return True
    # Page-number-padded TOC: lines ending with multiple spaces + a page number.
    # Pattern: 3 or more spaces followed by digits at end-of-line.
    # In a 200-char sample, two or more such occurrences indicates a TOC.
    toc_page_pattern = re.compile(r"\s{3,}\d+\s*(?:\n|$)")
    if len(toc_page_pattern.findall(sample)) >= 2:
        return True
    return False


def _extract_business_blurb(txt: str, max_chars: int = 2000,
                            filing_form: str | None = None) -> str:
    """Extract business description section blurb from annual-report full text.

    Form-aware extraction:
      - 10-K (default): searches for "Item 1. Business" (correct for domestic filers).
      - 20-F / 40-F: searches for "Item 4. Information on the Company" (foreign filers).
        In a 20-F, Item 1 is the directors roster — garbage for theme-fit; the real
        business description lives under Item 4.

    TOC detection: after each match, inspect the first ~200 chars for prose
    density (>= 50 alpha chars and dot/digit fraction <= 40%). If it looks like
    a table-of-contents entry, advance to the next occurrence of the pattern.
    This prevents returning "Business........... 3" noise.

    Returns empty string if no meaningful prose is found — the theme-fit gate
    already falls back to WebSearch on empty blurb (correct degradation).
    """
    low = txt.lower()
    is_foreign = (filing_form or "").upper() in ("20-F", "40-F")

    if is_foreign:
        # 20-F / 40-F: business description is "Item 4. Information on the Company"
        # Also try generic "business overview" as a fallback for variations.
        patterns = [
            r"item\s+4[\.\-\s]+(information on the company|business overview|the business)",
            r"item\s+4\b",  # bare "item 4" fallback
        ]
    else:
        # 10-K: standard "Item 1. Business" heading
        patterns = [
            r"item\s+1[\.\-\s]+business",   # "item 1. business" or "item 1 business"
            r"item\s+1\b",                   # bare "item 1" fallback
        ]

    for pat in patterns:
        start = 0
        while True:
            m = re.search(pat, low[start:])
            if not m:
                break
            idx = start + m.end()
            candidate = txt[idx:idx + max_chars + 200].strip().lstrip("\r\n\t ")
            if not _looks_like_toc(candidate):
                return candidate[:max_chars]
            # TOC hit, advance past this match and try the next occurrence
            start = idx
        # If we exhausted all occurrences for this pattern, try the next pattern.
    return ""


def killflag_scan(ticker: str) -> dict:
    """Read the latest annual filing and retain disclosure evidence with its polarity.

    Going-concern and material-weakness flags distinguish current assertions,
    explicit negatives and completed remediation. Unsupported or conditional
    statements yield None and disclosure_review_required, with original spans.

    Also extracts business_blurb (Item 1 first ~2000 chars) for theme-fit gate reuse,
    avoiding redundant WebSearch in theme-fit-gate.js.

    Phase 4 — 20-F / 40-F graceful fallback:
    If get_filings(form="10-K", amendments=False) returns no results, falls back to
    20-F then 40-F. Foreign-domiciled filers (shipping, some industrials/mining) file
    20-F/40-F; going-concern and material-weakness language is structurally similar.
    The same disclosure rules and business_blurb extraction apply to each form.
    Sets out["filing_form"] to the form type that was actually read.
    """
    out = {f"kf_{k}": 0 for k in KILL_PHRASES}
    out.update(kf_going_concern=None, kf_substantial_doubt=None, kf_material_weakness=None,
               disclosure_evidence={}, disclosure_review_required=True)
    out["kf_scanned"] = False
    out["business_blurb"] = ""
    out["filing_form"] = None
    # P3, concentration fields, surfaced at the cheap-pass stage from the same full text.
    out["top_customer_pct"] = None
    out["top_program_pct"] = None
    out["concentration_flag"] = None
    out["concentration_detail"] = None
    try:
        c = Company(ticker)
        f = None
        form_used = None
        # Primary: 10-K (amendments=False, 10-K/A 修正件常缺 going-concern 全文)
        fl = c.get_filings(form="10-K", amendments=False)
        if fl is not None and len(fl):
            f = fl.latest(1)
            form_used = "10-K"
        # Fallback 1: 20-F (foreign-domiciled filers, Phase 4)
        if f is None:
            fl20 = c.get_filings(form="20-F", amendments=False)
            if fl20 is not None and len(fl20):
                f = fl20.latest(1)
                form_used = "20-F"
        # Fallback 2: 40-F (Canadian filers, Phase 4)
        if f is None:
            fl40 = c.get_filings(form="40-F", amendments=False)
            if fl40 is not None and len(fl40):
                f = fl40.latest(1)
                form_used = "40-F"
        if f is None:
            return out
        out["filing_form"] = form_used
        txt = f.text() if hasattr(f, "text") else str(f.obj())
        if not isinstance(txt, str) or not txt.strip():
            out["error"] = "Annual filing text is unavailable"
            return out
        low = txt.lower()
        evidence = scan_disclosures(txt)
        out["disclosure_evidence"] = evidence
        out["disclosure_review_required"] = any(row["flag"] is None for row in evidence.values())
        for name, phrase in KILL_PHRASES.items():
            topic = "going_concern" if name == "substantial_doubt" else name
            if topic in evidence:
                flag = evidence[topic]["flag"]
                out[f"kf_{name}"] = None if flag is None else int(flag)
            else:
                out[f"kf_{name}"] = int(phrase in low)
        out["kf_scanned"] = True
        # Extract business blurb for theme-fit gate, form-aware (C fix):
        # 20-F/40-F: Item 4 "Information on the Company"; 10-K: Item 1 "Business"
        out["business_blurb"] = _extract_business_blurb(txt, filing_form=form_used)
        # P3, magnitude-based concentration from the same full text. Reuses the P3 owner's
        # deterministic extractor (deepdive_data) so cheap_pass and deepdive agree on the
        # contract; surfacing concentration_flag here lets score() reject a ">60% single-program
        # / >40% single-customer" kill BEFORE the expensive deepdive runs.
        _tc, _tp, _cd = _extract_concentration(txt)
        out["top_customer_pct"] = _tc
        out["top_program_pct"] = _tp
        out["concentration_flag"] = _concentration_flag(_tc, _tp)
        out["concentration_detail"] = _cd
        if _cd and "ambiguous_concentration_clause" in _cd:
            out["disclosure_review_required"] = True
    except Exception as e:
        print(f"  [warn] killflag {ticker}: {e}", file=sys.stderr)
    return out


def get_concept_series(cik: str, concept: str) -> list:
    """拉某 XBRL 概念的时间序列(取 USD 单位的全部值)。"""
    url = FACTS.format(cik=str(cik).zfill(10), concept=concept)
    try:
        r = http_get(url, timeout=20)
        if r.status_code != 200:
            return []
        units = r.json().get("units", {})
        vals = units.get("USD") or units.get("USD/shares") or []
        return sorted(vals, key=lambda x: x.get("end", ""))
    except Exception:
        return []


def latest_val(series: list):
    return series[-1]["val"] if series else None


def health_check(row) -> dict:
    """单公司机械体检:runway / 现金流质量 / 稀释 / kill-flag。"""
    cik = str(row.get("cik", "")).strip()
    if not re.fullmatch(r"[0-9]{1,10}", cik) or int(cik) == 0:
        raise ValueError("Valid SEC issuer identity required before financial screening")
    out = {"ticker": row["ticker"], "name": row["name"], "mktcap": row.get("mktcap")}

    # --- 财务硬数据(XBRL) ---
    cash = latest_val(get_concept_series(cik, "CashAndCashEquivalentsAtCarryingValue"))
    time.sleep(0.15)
    ni = get_concept_series(cik, "NetIncomeLoss")
    time.sleep(0.15)
    ocf = get_concept_series(cik, "NetCashProvidedByUsedInOperatingActivities")
    time.sleep(0.15)
    rev = get_concept_series(cik, "Revenues") or get_concept_series(
        cik, "RevenueFromContractWithCustomerExcludingAssessedTax")
    time.sleep(0.15)

    out["cash"] = cash
    out["net_income"] = latest_val(ni)
    out["ocf_latest"] = latest_val(ocf)
    out["revenue"] = latest_val(rev)

    # runway:现金 / 季度净烧钱(用最近 OCF 近似;OCF>0 则不烧)
    burn = None
    if ocf:
        recent_ocf = ocf[-1]["val"]
        if recent_ocf < 0 and cash is not None:
            burn = cash / (abs(recent_ocf))  # 单位=该 OCF 期数(粗略,多为年度)
    out["runway_periods"] = round(burn, 1) if burn is not None else None

    # 现金流质量:净利>0 但 OCF<0 = 红旗
    out["flag_ocf_ni_divergence"] = (
        out["net_income"] is not None and out["ocf_latest"] is not None
        and out["net_income"] > 0 and out["ocf_latest"] < 0
    )

    # --- kill-flag 全文扫描(edgartools 读 10-K 全文,精准判定)---
    flags = killflag_scan(row["ticker"])
    out.update(flags)
    # 计数:going_concern+substantial_doubt 同时命中才算"持续经营"1票(避免例行提及误报)
    has_going_concern = (flags.get("kf_going_concern") and flags.get("kf_substantial_doubt"))
    going = 1 if has_going_concern else 0
    out["killflag_count"] = (
        going
        + (flags.get("kf_material_weakness") or 0)
        + flags.get("kf_death_spiral", 0)
        + flags.get("kf_reverse_split", 0)
    )
    time.sleep(0.3)
    return out


def score(df: pd.DataFrame) -> pd.DataFrame:
    """0-100 体检分 + 淘汰判定。"""
    df = df.copy()
    if len(df) == 0:
        numeric = ("mktcap", "cash", "net_income", "ocf_latest", "revenue",
                   "runway_periods", "killflag_count", "health_score",
                   "top_customer_pct", "top_program_pct")
        boolean = ("flag_ocf_ni_divergence", "kf_scanned", "disclosure_review_required",
                   "reject_going_concern", "reject_killflags", "reject_burn",
                   "reject_concentration", "rejected", "health_score_complete")
        for col in numeric:
            df[col] = pd.Series(dtype="float64")
        for col in boolean:
            df[col] = pd.Series(dtype="bool")
        for col in ("ticker", "name", "concentration_flag", "concentration_detail",
                    "business_blurb", "filing_form", "disclosure_evidence"):
            df[col] = pd.Series(dtype="object")
        for key in KILL_PHRASES:
            df[f"kf_{key}"] = pd.Series(dtype="float64")
        return df
    # 淘汰规则(kill-flag 计数已收紧,going concern 需双命中才计1)
    zero = pd.Series(0, index=df.index)
    df["reject_going_concern"] = (df.get("kf_going_concern", zero).fillna(0).astype(bool)
                                  & df.get("kf_substantial_doubt", zero).fillna(0).astype(bool))
    df["reject_killflags"] = df["killflag_count"] >= 2
    # I4: use OCF (cash burn), not GAAP net_income, for burn rejection.
    # net_income < 0 conflates non-cash GAAP losses (impairments, write-offs) with cash distress.
    # A company with positive OCF and a non-cash impairment loss is NOT burning cash.
    # reject_burn = short runway AND negative operating cash flow (actual cash burn).
    df["reject_burn"] = df["runway_periods"].notna() & (df["runway_periods"] < 1.0) & \
                        (df["ocf_latest"].fillna(0) < 0)
    # P3, concentration kill-flag is a hard reject at the cheap-pass stage.
    # concentration_flag=="kill" (>60% single-program OR >40% single-customer) is a
    # BUY-blocking concentration; reject before deepdive.
    # "watch" does NOT reject here, it flows through to the deepdive/rubric WATCH-cap.
    if "concentration_flag" in df.columns:
        df["reject_concentration"] = df["concentration_flag"].fillna("") == "kill"
    else:
        df["reject_concentration"] = False
    df["rejected"] = (df["reject_going_concern"] | df["reject_killflags"]
                      | df["reject_burn"] | df["reject_concentration"])
    # 简单体检分:从100扣
    s = pd.Series(100.0, index=df.index)
    s -= df["killflag_count"].fillna(0) * 20
    s -= df["flag_ocf_ni_divergence"].astype(int) * 15
    s -= (df["revenue"].fillna(0) <= 0).astype(int) * 25
    s -= (df["runway_periods"].fillna(99) < 2).astype(int) * 20
    df["health_score"] = s.clip(0, 100)
    # The numeric score summarizes observed flags. Unknown disclosure evidence
    # remains eligible for further investigation, but cannot be labeled complete.
    unresolved = df.get("disclosure_review_required", pd.Series(True, index=df.index))
    scanned = df.get("kf_scanned", pd.Series(False, index=df.index))
    df["health_score_complete"] = scanned.fillna(False).astype(bool) & ~unresolved.fillna(True).astype(bool)
    return df


def resolve_ceiling(cand: pd.DataFrame, max_mcap: float,
                    watch_max: float | None = None,
                    shares_fn=None) -> pd.DataFrame:
    """P5/P12 — resolve the market-cap ceiling INSIDE cheap_pass, before the expensive deepdive.

    For each candidate row: resolve mktcap via the _common fallback chain when it is
    null/non-positive (yfinance -> SEC companyfacts shares x price), then tag a band via
    band_for. Only the "large" band (> watch_band_max) is excluded as out-of-scope. The
    "deep", "watch", AND "unknown" bands FLOW THROUGH into the body health check — a null
    mktcap remains explicit as unknown when resolution is unavailable.

    SEC shares times price reconstruction precedes the size filter. An eligible
    reconstruction receives its resolved band before exclusion; unresolved rows
    continue with the unknown band. shares_fn permits isolated acquisition controls.

    Sets/overwrites these columns on the returned frame:
      - mktcap         (resolved, may stay None for unknown)
      - mktcap_source  ("yfinance" / "sec_shares_x_price" / "unresolved")
      - band           ("deep" / "watch" / "large" / "unknown")
    and returns only the rows that are NOT "large".
    """
    if watch_max is None:
        watch_max = setting("/universe/watch_band_max")
    cand = cand.copy()
    if "mktcap_source" not in cand.columns:
        cand["mktcap_source"] = None
    resolved, sources, bands = [], [], []
    for _, row in cand.iterrows():
        mc = row.get("mktcap")
        # Treat None / NaN / non-positive as "needs resolution".
        needs = mc is None or (isinstance(mc, float) and mc != mc) or (
            isinstance(mc, (int, float)) and mc <= 0)
        if needs:
            # P12: resolve (incl. SEC shares x price) BEFORE banding/size-exclusion.
            if shares_fn is not None:
                mc, src = resolve_mktcap(None, row.get("price"), row.get("cik"),
                                         shares_fn=shares_fn)
            else:
                mc, src = resolve_mktcap(None, row.get("price"), row.get("cik"))
        else:
            mc = float(mc)
            src = row.get("mktcap_source") or "yfinance"
        band = band_for(mc, max_mcap, watch_max)
        resolved.append(mc)
        sources.append(src)
        bands.append(band)
    cand["mktcap"] = resolved
    cand["mktcap_source"] = sources
    cand["band"] = bands
    # Exclude only out-of-scope large caps; unknown flows through (not dropped).
    return cand[cand["band"] != "large"].copy()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", required=False)
    ap.add_argument("--max-mcap", type=float, default=argparse.SUPPRESS,
                    help="deep band ceiling for this run (default: settings /universe/market_cap_max)")
    ap.add_argument("--limit", type=int, default=0, help="只测前N家(调试用)")
    ap.add_argument("--out-slug", default="", help="输出文件名 slug(多主题区分)")
    args = ap.parse_args()
    use_cli(args)
    args.max_mcap = setting("/universe/market_cap_max")

    if not args.universe:
        ap.error("--universe is required")

    if args.limit < 0 or not 0 < args.max_mcap < float("inf"):
        ap.error("--limit must be nonnegative and --max-mcap finite and positive")
    uni_path = Path(args.universe)
    is_json = uni_path.suffix.lower() == ".json"
    required = {"ticker", "cik", "name"}
    try:
        if is_json:
            records = json.loads(uni_path.read_text(encoding="utf-8"))
            if not isinstance(records, list) or any(
                    not isinstance(row, dict) or not required.issubset(row) for row in records):
                raise ValueError("JSON must be a list of records with ticker, cik and name")
            uni = pd.DataFrame(records) if records else pd.DataFrame(columns=sorted(required))
        elif uni_path.suffix.lower() == ".csv":
            uni = pd.read_csv(uni_path, dtype={"ticker": str, "cik": str, "name": str})
            if not (required | {"smallcap_candidate"}).issubset(uni.columns):
                raise ValueError("CSV requires ticker, cik, name and smallcap_candidate columns")
            if not uni["smallcap_candidate"].isin([True, False]).all():
                raise ValueError("smallcap_candidate must contain boolean values")
        else:
            raise ValueError("--universe must be a JSON or CSV file")
        for col in required:
            if any(isinstance(value, bool) or (not pd.isna(value) and not isinstance(value, (str, int)))
                   for value in uni[col]):
                raise ValueError(f"invalid {col} value")
            uni[col] = uni[col].fillna("").astype(str)
        for col in ("mktcap", "price"):
            if col not in uni:
                uni[col] = None
            uni[col] = pd.to_numeric(uni[col], errors="raise")
    except (OSError, ValueError, TypeError) as exc:
        ap.error(f"invalid --universe: {exc}")
    upstream = read_stage_receipt(uni_path, len(uni))
    if upstream["status"] == "invalid":
        ap.error("--universe has an invalid or mismatched completion receipt")
    event_binding = None
    if upstream.get("stage") in {"event_spinoffs", "event_insider_clusters"}:
        from _event_admission import artifact_binding, write_event_admission
        if reports_dir().resolve() != uni_path.resolve().parent:
            ap.error("Event screening must write to the discovery run directory")
        event_binding = artifact_binding(uni_path)
    cand = uni.copy() if is_json else uni[uni["smallcap_candidate"] == True].copy()
    # Parsing and structural validation finish before provider initialization.
    if not cand.empty:
        init_edgar()
    cand = resolve_ceiling(cand, args.max_mcap)
    selected_count = len(cand)
    eligible_bands = cand["band"].to_dict()
    if args.limit:
        cand = cand.sort_values("mktcap").head(args.limit)
    decisions = {}
    for source_index, row in uni.iterrows():
        input_band = row.get("band")
        if not isinstance(input_band, str) or not input_band:
            input_band = "unknown"
        if not is_json and not row["smallcap_candidate"]:
            decision = "excluded_existing_candidate_flag"
        elif source_index not in eligible_bands:
            decision = "excluded_existing_large_band"
        elif source_index not in cand.index:
            decision = "not_processed_limit"
        else:
            decision = "pending"
        decisions[str(source_index)] = {
            "input_index": int(source_index), "cik": row["cik"], "ticker": row["ticker"],
            "band": eligible_bands.get(source_index, "large" if
                decision == "excluded_existing_large_band" else input_band),
            "screening_decision": decision}
    print(f"对 {len(cand)} 家小盘候选做机械体检...", file=sys.stderr)

    rows, work, scored_indices = [], [], []
    for i, (source_index, r) in enumerate(cand.iterrows()):
        identity = f"{r['cik']}:{r['ticker']}"
        try:
            result = health_check(r)
        except Exception:
            item = stage_work("cheap_health", identity, status="unavailable", reason="health_check_failed")
            decisions[str(source_index)]["screening_decision"] = "unavailable"
        else:
            result.update(input_index=int(source_index), cik=str(r["cik"]))
            rows.append(result)
            scored_indices.append(source_index)
            complete = (bool(result.get("kf_scanned"))
                        and not result.get("disclosure_review_required", True)
                        and all(pd.notna(result.get(key)) for key in
                                ("cash", "net_income", "ocf_latest", "revenue")))
            item = stage_work("cheap_health", identity,
                              status="complete" if complete else "unavailable",
                              reason="" if complete else "missing_health_evidence")
        item["band"] = r.get("band", "unknown")
        item["input_index"] = int(source_index)
        decisions[str(source_index)]["evidence_complete"] = item["status"] == "complete"
        work.append(item)
        if (i + 1) % 10 == 0:
            print(f"  体检 {i+1}/{len(cand)}", file=sys.stderr)
    df = pd.DataFrame(rows)
    df = score(df)
    for score_index, scored in df.iterrows():
        decisions[str(scored_indices[score_index])]["screening_decision"] = (
            "rejected_existing_policy" if scored["rejected"] else "retained")
    df = df.sort_values(["rejected", "health_score"], ascending=[True, False])

    date = today()
    tag = f"{args.out_slug}_" if args.out_slug else ""
    out = prepare_stage_output(report_path(f"cheappass_{tag}{date}.csv"))
    df.to_csv(out, index=False)
    reasons = ["limit_truncated"] if len(cand) < selected_count else []
    completion = stage_completion("cheap_pass", len(df), work=work,
                                  upstream=[upstream], reasons=reasons)
    completion["selected_count"] = selected_count
    completion["input_count"] = len(uni)
    completion["input_artifact"] = str(uni_path.resolve())
    completion["attempted_count"] = len(cand)
    completion["scored_count"] = len(df)
    completion["decisions"] = list(decisions.values())
    if event_binding is not None:
        if artifact_binding(uni_path) != event_binding:
            raise ValueError("Event discovery changed during screening")
        completion["input"] = event_binding
    write_stage_receipt(out, completion)
    event_completion = None
    if event_binding is not None:
        admitted, event_completion = write_event_admission(uni_path, out)
        print(f"Event admission: {admitted}; status: {event_completion['status']}")

    survivors = df[~df["rejected"]]
    print(f"\n=== Cheap pass 结果 ===")
    print(f"体检 {len(df)} 家 | 淘汰 {df['rejected'].sum()} 家 | 幸存 {len(survivors)} 家")
    print(f"\n幸存者(按体检分,进 deep dive 候选):")
    for _, r in survivors.head(15).iterrows():
        rev = f"${r['revenue']/1e6:.0f}M" if pd.notna(r['revenue']) else "无营收"
        print(f"  {r['ticker']:8} 分{r['health_score']:5.0f}  kill-flag {int(r['killflag_count'])}  营收{rev:>8}  {r['name'][:32]}")
    print(f"\n被淘汰(kill-flag>=3 或烧钱):")
    for _, r in df[df["rejected"]].head(12).iterrows():
        print(f"  {r['ticker']:8} kill-flag {int(r['killflag_count'])}  {r['name'][:36]}")
    print(f"\n清单: {out}")
    print(f"Stage status: {completion['status']}")
    return 0 if (completion["status"] == "complete"
                 and (event_completion is None or event_completion["status"] == "complete")) else 2


if __name__ == "__main__":
    sys.exit(main())
