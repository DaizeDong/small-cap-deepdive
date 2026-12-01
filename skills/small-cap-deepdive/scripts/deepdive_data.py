"""
deepdive_data.py — Stage 1 深度尽调的数据拉取层(机械部分)

对 cheap pass 幸存者,拉齐 deep dive 所需的结构化数据:
  - 财务序列(收入/净利/OCF/现金/资产/权益,多期)→ 增长质量、runway、现金流质量
  - 稀释史(流通股 YoY)
  - OpenInsider 当前交易页面；EDGAR Form 4 解析尚未实现
  - 10-K 关键章节文本(business/risk factors)供判断层读
设计依据:reference/mechanical-checks.md。

判断层(护城河/管理层/估值/多空论点)由 agent 读这些数据后做,不在此脚本。
本脚本只负责"把硬数据摆到桌上",防止 agent 凭记忆/叙事编。

Private path setup:
    Initialize a versioned PRIVATE companion with SMALL_CAP_DEEPDIVE_CONFIG.
    Set REPORTS_ROOT to the absolute path returned by _common.reports_dir():
        python -c "import sys; sys.path.insert(0, 'scripts'); from _common import reports_dir; print(reports_dir())"
    The resolver includes SMALLCAP_RUN when set and fails if initialization is missing.

Usage (REPORTS_ROOT is the resolved absolute private path):
    python scripts/deepdive_data.py --ticker SYNTA --cik 0000000123
    python scripts/deepdive_data.py --candidates "${REPORTS_ROOT}/candidates_gate2_survivors.json"
Standalone output uses _common.reports_dir() and retains unbound_single_input.
Batch output stays beside the validated survivor artifact with its stage receipts.
"""
from __future__ import annotations
import argparse
import hashlib
import math
import json
import re
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path


# sys.path shim so this script can be run directly from scripts/
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import init_edgar, UA, reports_dir, today, CFG, http_get
from _common import edgar_company as Company
from filter_by_sic import (stage_completion, stage_work, stage_receipt_path,
                           prepare_stage_output, write_stage_receipt, read_stage_receipt)
from _cash_flow_evidence import paired_annual_sum_evidence

# v0.3.3 refactor, the mechanical concept-pull layer and the derived-flag computations were
# extracted into sibling modules to shrink this orchestrator. They are re-exported below so the
# PUBLIC API (deepdive_data.<symbol>) is UNCHANGED for every consumer (valuation imports pull;
# cheap_pass imports _extract_concentration / _concentration_flag; etc.). NO behavior change.
#   _deepdive_concepts.py, XBRL companyconcept fetchers + concept-cascade constants + IFRS merge.
#   _deepdive_flags.py, derived-flag computations (concentration / trajectory / debt guards / ...).
# Their shared evidence/completion helpers never import this orchestrator. The selftest
# monkeypatches _deepdive_concepts._one_concept (via the
# _dc alias), the single fetcher every concept/flag helper resolves through.
import _deepdive_concepts as _dc
from _deepdive_concepts import (
    FACTS, DEI_FACTS, IFRS_FACTS, SEC_COMPANY_TICKERS_URL,
    REVENUE_CONCEPTS,
    IFRS_REVENUE_CONCEPTS, IFRS_NET_INCOME_CONCEPTS, IFRS_OCF_CONCEPTS,
    LESSOR_SIC_CODES, LEASE_INCOME_CONCEPTS, PPE_FLEET_CONCEPTS, _LESSOR_PPE_RATIO,
    DEBT_CONCEPTS_PRIMARY, DEBT_CONCEPT_FALLBACK1, DEBT_CONCEPT_FALLBACK1B,
    DEBT_CONCEPT_FALLBACK1C, DEBT_CONCEPT_FALLBACK2, DEBT_SUM_CONCEPTS,
    OPERATING_LEASE_CONCEPTS, _DEBT_STALE_DAYS,
    DA_CONCEPTS, CAPEX_CONCEPT,
    EBIT_PRIMARY_CONCEPT, EBIT_PRETAX_CONCEPTS, EBIT_INTEREST_CONCEPTS,
    INSURANCE_CONCEPTS,
    _one_concept, concept_series, concept_series_asof, concept_series_with_ifrs,
    _shares_series, pct_growth,
    _get_sec_tickers,
    _debt_series, _da_series, _ebit_with_source, _operating_lease_liability,
    reset_asof_filed_tracker, get_asof_max_filed,
)
from _deepdive_flags import (
    _CONC_SINGLE_CUSTOMER, _CONC_SINGLE_PROGRAM, _CONC_REVENUE_TERM, _CONC_PCT, _CONC_WINDOW,
    _CONC_SEGMENT_CTX, _CONC_SEGMENT_POSSESSIVE, _CONC_DIVERSIFIED_CUSTOMERS,
    _validate_ticker_entity, _low_revenue_loss_ratio, _insurance_concepts_present,
    _lessor_asset_heavy, _foreign_filer_unvaluable, _check_debt_quality, _debt_for_ev,
    _extract_concentration, _concentration_flag,
    _annual_vals, _trajectory_fields, _NORM_YEARS,
    _normalized_fcf_proxy, _normalization_masks_current_loss,
    distress_core4,
)

# Non-open-market transaction codes to exclude (RSU grants, option exercises, gifts, etc.)
_EXCLUDE_CODES = {"A", "M", "G", "D", "F", "I", "J", "L", "U", "W", "X", "Z"}


def _parse_insider_page(html: str, ticker: str, response_url: str,
                        observed_at: str) -> dict:
    """Accept a bounded OpenInsider result only when its schema and scope are known."""
    import hashlib
    import math
    from datetime import date, timedelta
    from html.parser import HTMLParser
    from urllib.parse import parse_qs, urlsplit

    result = {
        "available": False, "status": "unavailable", "source": "openinsider",
        "buys": 0, "sells": 0, "open_market_buys": 0, "open_market_sells": 0,
        "buy_value": 0, "sell_value": 0, "net_signal": None,
        "provenance": {"ticker": ticker, "response_url": response_url,
                       "observed_at": observed_at, "row_limit": 100},
    }
    proof = result["provenance"]

    def unavailable(reason, *, incomplete=False):
        result.update(status="incomplete" if incomplete else "unavailable",
                      reason=reason, error=f"openinsider:{reason}")
        return result

    try:
        observed = date.fromisoformat(observed_at)
        response = urlsplit(response_url)
        query = parse_qs(response.query, keep_blank_values=True)
    except (TypeError, ValueError):
        return unavailable("response_scope_invalid")
    expected_query = {"s": ticker, "fd": "730", "td": "0", "xp": "1",
                      "xs": "1", "cnt": "100", "page": "1"}
    if (response.scheme not in {"http", "https"}
            or response.hostname not in {"openinsider.com", "www.openinsider.com"}
            or response.path != "/screener"
            or any(query.get(key) != [value] for key, value in expected_query.items())):
        return unavailable("response_scope_mismatch")
    if not isinstance(html, str):
        return unavailable("response_body_invalid")
    proof.update(html_sha256=hashlib.sha256(html.encode("utf-8")).hexdigest(),
                 window_basis="filing_date", window_days=730,
                 window_start=(observed - timedelta(days=730)).isoformat(),
                 window_end=observed_at, scope_evidence="response_query")

    class Tables(HTMLParser):
        def __init__(self):
            super().__init__()
            self.stack = []
            self.tables = []
            self.links = []

        def handle_starttag(self, tag, attrs):
            attributes = dict(attrs)
            if tag == "a" and attributes.get("href"):
                self.links.append(attributes["href"])
            if tag == "table":
                self.stack.append({"rows": [], "row": None, "cell": None,
                                   "malformed": False, "closed": False})
            if not self.stack:
                return
            table = self.stack[-1]
            if tag == "tr":
                table["malformed"] |= table["row"] is not None
                table["row"] = []
            elif tag in {"td", "th"} and table["row"] is not None:
                table["malformed"] |= table["cell"] is not None
                table["cell"] = []

        def handle_data(self, data):
            if self.stack and self.stack[-1]["cell"] is not None:
                self.stack[-1]["cell"].append(data)

        def handle_endtag(self, tag):
            if not self.stack:
                return
            table = self.stack[-1]
            if tag in {"td", "th"} and table["cell"] is not None:
                table["row"].append(" ".join("".join(table["cell"]).split()))
                table["cell"] = None
            elif tag == "tr" and table["row"] is not None:
                table["rows"].append(table["row"])
                table["row"] = None
            elif tag == "table":
                table["malformed"] |= table["row"] is not None or table["cell"] is not None
                table["closed"] = True
                self.tables.append(self.stack.pop())

    parser = Tables()
    parser.feed(html)
    parser.close()
    names = {"filing": "filing date", "trade": "trade date", "ticker": "ticker",
             "code": "trade type", "value": "value"}
    candidates = []
    for table in [*parser.tables, *parser.stack]:
        for index, row in enumerate(table["rows"]):
            normalized = [cell.casefold() for cell in row]
            if all(normalized.count(label) == 1 for label in names.values()):
                columns = {key: normalized.index(label) for key, label in names.items()}
                candidates.append((table["rows"][index + 1:], columns, len(row), table))
                break
    if len(candidates) != 1:
        return unavailable("recognized_table_missing" if not candidates else "ambiguous_tables")
    rows, columns, width, selected_table = candidates[0]
    if selected_table["malformed"] or not selected_table["closed"]:
        return unavailable("table_not_closed")
    proof.update(schema="openinsider_trade_table", columns=columns,
                 table_rows=len(rows), parsed_rows=0, excluded_rows=0)
    empty_messages = {"no results found", "no results found.",
                      "no matching transactions found", "no matching transactions found."}
    explicit_zero = (len(rows) == 1 and len(rows[0]) == 1
                     and rows[0][0].casefold() in empty_messages)
    if not rows:
        return unavailable("empty_table_without_zero_evidence", incomplete=True)
    if explicit_zero:
        rows = []
    for link in parser.links:
        try:
            page_query = parse_qs(urlsplit(link).query)
        except ValueError:
            return unavailable("pagination_link_invalid", incomplete=True)
        if not page_query.get("s") or page_query.get("s") == [ticker]:
            pages = page_query.get("page", [])
            if any(value.isdecimal() and int(value) > 1 for value in pages):
                return unavailable("additional_results_page", incomplete=True)
    if len(rows) >= proof["row_limit"]:
        return unavailable("row_limit_reached", incomplete=True)

    buys = sells = 0
    buy_value = sell_value = 0.0
    for row in rows:
        if len(row) != width:
            return unavailable("malformed_transaction_row", incomplete=True)
        if row[columns["ticker"]].upper() != ticker:
            return unavailable("row_ticker_mismatch", incomplete=True)
        try:
            filing = date.fromisoformat(row[columns["filing"]][:10])
            trade = date.fromisoformat(row[columns["trade"]][:10])
        except (TypeError, ValueError):
            return unavailable("row_date_invalid", incomplete=True)
        if not observed - timedelta(days=730) <= filing <= observed or trade > filing:
            return unavailable("row_outside_filing_window", incomplete=True)
        code_match = re.fullmatch(r"([A-Z])(?:\s*-\s*.+)?", row[columns["code"]])
        if code_match is None:
            return unavailable("transaction_code_invalid", incomplete=True)
        code = code_match.group(1)
        if code in _EXCLUDE_CODES:
            proof["excluded_rows"] += 1
            continue
        if code not in {"P", "S"}:
            return unavailable("transaction_code_unsupported", incomplete=True)
        text = row[columns["value"]].strip()
        if text.startswith("(") and text.endswith(")"):
            text = text[1:-1]
        if not re.fullmatch(r"[+-]?\$?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", text):
            return unavailable("transaction_value_invalid", incomplete=True)
        amount = abs(float(text.replace("$", "").replace(",", "")))
        if not math.isfinite(amount):
            return unavailable("transaction_value_invalid", incomplete=True)
        if code == "P":
            buys += 1
            buy_value += amount
        else:
            sells += 1
            sell_value += amount
        proof["parsed_rows"] += 1

    if not math.isfinite(buy_value) or not math.isfinite(sell_value):
        return unavailable("transaction_total_nonfinite", incomplete=True)
    proof.update(complete=True, explicit_zero=explicit_zero,
                 scope_evidence="response_query_and_result_table")
    result.update(available=True, status="available", open_market_buys=buys,
                  open_market_sells=sells, buys=buys, sells=sells,
                  buy_value=round(buy_value), sell_value=round(sell_value),
                  net_signal="net_buy" if buys > sells else "net_sell" if sells > buys else "neutral")
    return result


def insider_trades(ticker: str, cik: str = "") -> dict:
    """Fetch the bounded OpenInsider filing window; EDGAR Form 4 is unsupported."""
    from urllib.parse import urlencode

    source = CFG["insider_source"]
    if source == "edgar":
        return {"available": False, "note": "edgar source not yet implemented"}
    if source != "openinsider":
        return {"available": False, "error": f"unknown insider_source: {source}"}
    ticker = ticker.strip().upper() if isinstance(ticker, str) else ""
    if not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", ticker):
        return {"available": False, "source": source, "net_signal": None,
                "reason": "ticker_invalid"}
    params = {
        "s": ticker, "o": "", "pl": "", "ph": "", "ll": "", "lh": "",
        "fd": "730", "fdr": "", "td": "0", "tdr": "", "fdlyl": "", "fdlyh": "",
        "daysago": "", "xp": "1", "xs": "1", "vl": "", "vh": "", "ocl": "", "och": "",
        "sic1": "-1", "sicl": "100", "sich": "9999", "grp": "0", "nfl": "", "nfh": "",
        "nil": "", "nih": "", "nol": "", "noh": "", "v2l": "", "v2h": "",
        "oc2l": "", "oc2h": "", "sortcol": "0", "cnt": "100", "page": "1",
    }
    try:
        response = http_get("http://openinsider.com/screener?" + urlencode(params), timeout=30)
        if response.status_code != 200:
            return {"available": False, "source": source, "net_signal": None,
                    "reason": "http_error", "error": f"http {response.status_code}"}
        return _parse_insider_page(
            response.text, ticker, str(getattr(response, "url", "")),
            datetime.now(timezone.utc).date().isoformat())
    except Exception as error:
        return {"available": False, "source": source, "net_signal": None,
                "reason": "fetch_or_parse_failed", "error": type(error).__name__}


def _latest_filing_asof(filings, as_of: str | None):
    """PIT helper — pick the latest filing in `filings` with filing_date <= as_of.

    `filings` is an edgartools EntityFilings collection. When as_of is None this returns
    filings.latest(1) (the live default — byte-identical to the pre-PIT path). When as_of is set,
    it scans the collection, keeps only entries whose filing_date <= as_of, and returns the one
    with the most recent filing_date (no look-ahead). Returns None when the collection is empty or
    nothing was filed on/before as_of. Fully guarded — any edgartools shape surprise degrades to
    None rather than raising.
    """
    if filings is None or not len(filings):
        return None
    if as_of is None:
        return filings.latest(1)
    best = None
    best_date = None
    try:
        for f in filings:
            fd = str(getattr(f, "filing_date", "") or "")
            if not fd or fd > as_of:
                continue
            if best_date is None or fd > best_date:
                best_date = fd
                best = f
    except Exception:
        return None
    return best


def tenk_sections(ticker: str, cik: str = "", as_of: str | None = None) -> dict:
    """取最新年报的关键文本片段(business + risk factors 节选)供判断层读。

    Phase 4 — 20-F / 40-F graceful fallback:
    If no 10-K filing is found, falls back to 20-F then 40-F.
    Foreign-domiciled filers (shipping, some industrials/mining) file 20-F/40-F.
    Going-concern/material-weakness language is structurally similar in 20-F.
    XBRL concept_series (us-gaap companyfacts) already works for foreign filers.
    Sets out["filing_form"] to the form type actually read.

    A1 — CIK fallback: when ticker is absent but cik is present, construct Company
    from int(cik) directly (edgartools supports numeric CIK construction).

    PIT — `as_of` (YYYY-MM-DD) restricts the 10-K/20-F/40-F selection to the latest filing with
    filing_date<=as_of (via _latest_filing_asof) instead of the all-time latest. as_of=None is the
    live default and returns the all-time latest filing (byte-identical to the pre-PIT path).
    """
    out = {"available": False}
    try:
        # A1: prefer CIK construction when ticker absent to handle pre-listing spinoffs
        if cik and not ticker:
            c = Company(int(cik))
        else:
            c = Company(ticker)
        f = None
        form_used = None
        # Primary: 10-K (amendments=False, 10-K/A 修正件常缺 going-concern 全文)
        fl = c.get_filings(form="10-K", amendments=False)
        f = _latest_filing_asof(fl, as_of)
        if f is not None:
            form_used = "10-K"
        # Fallback 1: 20-F (foreign-domiciled filers, Phase 4)
        if f is None:
            fl20 = c.get_filings(form="20-F", amendments=False)
            f = _latest_filing_asof(fl20, as_of)
            if f is not None:
                form_used = "20-F"
        # Fallback 2: 40-F (Canadian filers, Phase 4)
        if f is None:
            fl40 = c.get_filings(form="40-F", amendments=False)
            f = _latest_filing_asof(fl40, as_of)
            if f is not None:
                form_used = "40-F"
        if f is None:
            return out
        txt = f.text() if hasattr(f, "text") else str(f.obj())
        if not isinstance(txt, str) or not txt.strip():
            out["error"] = "Annual filing text is unavailable"
            return out
        low = txt.lower()
        out["available"] = True
        out["filing_form"] = form_used
        out["filing_date"] = str(getattr(f, "filing_date", ""))
        out["total_len"] = len(txt)
        from _filing_disclosures import scan_disclosures
        out["disclosure_evidence"] = scan_disclosures(txt)
        for name, finding in out["disclosure_evidence"].items():
            out["has_" + name] = finding["flag"]
        out["disclosure_review_required"] = any(
            finding["flag"] is None for finding in out["disclosure_evidence"].values())
        out["has_death_spiral"] = "variable conversion" in low
        # Extract concentration magnitudes from the full filing body because the
        # companyconcept endpoint does not expose dimensional member magnitudes.
        _tc, _tp, _cd = _extract_concentration(txt)
        out["top_customer_pct"] = _tc
        out["top_program_pct"] = _tp
        out["concentration_detail"] = _cd
        if _cd and "ambiguous_concentration_clause" in _cd:
            out["disclosure_review_required"] = True
        # Backward-compat boolean: True when any concentration magnitude was extracted OR the
        # legacy substring is present (preserves existing consumers reading this flag).
        out["customer_concentration_flag"] = (
            _tc is not None or _tp is not None
            or "customers accounted for" in low or "customer accounted for" in low
        )
        # 截取 risk factors 开头(供 agent 读真实风险)
        idx = low.find("risk factors")
        out["risk_excerpt"] = txt[idx:idx + 3000] if idx >= 0 else ""
    except Exception as e:
        out["error"] = str(e)
    return out


# ---------------------------------------------------------------------------
# P7: second-source sanity band (cross-validate SEC XBRL against yfinance)
# ---------------------------------------------------------------------------
# Internal consistency cannot establish agreement with an independent source.
# Compare eligible SEC-XBRL debt, revenue and shares with independently acquired
# values; a gross disagreement is an input-integrity reason to withhold BUY.
# This is a DATA-INTEGRITY gate (it is fine for it to gate), NOT a between-filings signal.
_CROSS_SOURCE_FLOOR = 1_000_000.0   # ignore near-zero/trivial fields (avoid div-by-tiny noise)
_CROSS_SOURCE_RATIO = 2.5           # max(a,b)/min(a,b) above this == gross disagreement


def _yf_second_source(ticker: str) -> dict | None:
    """P7 default fetch — pull total_debt / revenue / shares_outstanding from yfinance.

    Guarded end-to-end: returns None on ANY failure (no ticker, import error, network error,
    null .info). NEVER raises, NEVER blocks the deepdive — an absent second source must leave
    cross_source_checked=False (see _cross_source_check). Tries Ticker(t).info first, then the
    .balance_sheet / .financials frames, then .get_shares_full, taking the latest non-null.
    Injected into pull() via yf_fn so the selftest is network-free.
    """
    if not ticker:
        return None
    try:
        import yfinance as yf
    except Exception:
        return None
    out: dict = {"total_debt": None, "revenue": None, "shares_outstanding": None}
    try:
        t = yf.Ticker(ticker)
    except Exception:
        return None
    # 1) .info, the cheap path (totalDebt / totalRevenue / sharesOutstanding)
    try:
        info = t.info or {}
        for src, dst in (("totalDebt", "total_debt"),
                         ("totalRevenue", "revenue"),
                         ("sharesOutstanding", "shares_outstanding")):
            v = info.get(src)
            if v is not None and v > 0:
                out[dst] = float(v)
    except Exception:
        pass
    # 2) .balance_sheet fallback for total_debt (Total Debt row, latest column)
    if out["total_debt"] is None:
        try:
            bs = t.balance_sheet
            if bs is not None and "Total Debt" in bs.index:
                v = bs.loc["Total Debt"].dropna()
                if len(v):
                    out["total_debt"] = float(v.iloc[0])
        except Exception:
            pass
    # 3) .financials fallback for revenue (Total Revenue row, latest column)
    if out["revenue"] is None:
        try:
            fin = t.financials
            if fin is not None and "Total Revenue" in fin.index:
                v = fin.loc["Total Revenue"].dropna()
                if len(v):
                    out["revenue"] = float(v.iloc[0])
        except Exception:
            pass
    # 4) .get_shares_full fallback for shares (latest non-null)
    if out["shares_outstanding"] is None:
        try:
            sf = t.get_shares_full()
            if sf is not None and len(sf):
                v = sf.dropna()
                if len(v):
                    out["shares_outstanding"] = float(v.iloc[-1])
        except Exception:
            pass
    # All-None second source is no better than absent, surface as unavailable.
    if all(out[k] is None for k in out):
        return None
    return out


def _cross_source_check(sec_debt: float | None, sec_revenue: float | None,
                        sec_shares: float | None, second: dict | None) -> tuple[bool, bool, str]:
    """P7 comparator (network-free) — compare SEC-XBRL latest values to a second source.

    Returns (cross_source_checked, cross_source_mismatch, cross_source_detail) per CONTRACT:
      * checked   — True if at least one field had BOTH a SEC and a second-source value.
      * mismatch  — True if, for ANY field where both values are present and non-trivial
                    (abs > _CROSS_SOURCE_FLOOR), max(a,b)/min(a,b) > _CROSS_SOURCE_RATIO.
      * detail    — which field(s) disagreed + both values + the ratio (empty when no mismatch).
    Guard: a None/empty second source yields (False, False, "...") — NEVER a false block.
    """
    if not second:
        return False, False, "no second source (yfinance unavailable)"
    fields = (
        ("total_debt", sec_debt, second.get("total_debt")),
        ("revenue", sec_revenue, second.get("revenue")),
        ("shares_outstanding", sec_shares, second.get("shares_outstanding")),
    )
    checked = False
    disagreements: list[str] = []
    for name, a, b in fields:
        if a is None or b is None:
            continue
        # Both sides present but at least one trivially small -> skip (avoid div-by-tiny noise).
        if abs(a) <= _CROSS_SOURCE_FLOOR or abs(b) <= _CROSS_SOURCE_FLOOR:
            continue
        checked = True
        hi, lo = (abs(a), abs(b)) if abs(a) >= abs(b) else (abs(b), abs(a))
        ratio = hi / lo if lo else float("inf")
        if ratio > _CROSS_SOURCE_RATIO:
            disagreements.append(
                f"{name}: SEC={a/1e6:.1f}M vs yf={b/1e6:.1f}M (ratio {ratio:.1f}x)"
            )
    mismatch = len(disagreements) > 0
    if not checked:
        detail = "no field had both SEC and second-source values to compare"
    elif mismatch:
        detail = "gross disagreement (>2.5x) — " + "; ".join(disagreements)
    else:
        detail = "second source within 2.5x on all comparable fields"
    return checked, mismatch, detail


def _sic_observation(cik):
    """Bind submissions metadata to its issuer and retain failed observations."""
    request = {"cik": str(cik)[:10]}

    def result(code, status, reason="", **diagnostics):
        completion = stage_completion("sec_submissions_sic", int(bool(code)), work=[
            stage_work("sec_submissions", request["cik"], status=status, reason=reason)])
        completion.update(request=request, observation=diagnostics)
        return code, completion

    try:
        request["cik"] = _dc._share_cik(cik)
    except (TypeError, ValueError):
        return result(None, "invalid", "invalid_query_identity")
    url = f"https://data.sec.gov/submissions/CIK{request['cik']}.json"
    try:
        response = http_get(url, timeout=20)
    except Exception:
        return result(None, "unavailable", "request_failed")
    status = getattr(response, "status_code", None)
    if type(status) is not int:
        return result(None, "invalid", "invalid_http_response")
    if status != 200:
        return result(None, "unavailable", "http_status", http_status=status)
    try:
        payload = response.json()
    except Exception:
        return result(None, "invalid", "invalid_json", http_status=200)
    try:
        if not isinstance(payload, dict) or _dc._share_cik(payload.get("cik")) != request["cik"]:
            raise ValueError("submissions identity mismatch")
    except (TypeError, ValueError):
        return result(None, "invalid", "invalid_response_identity", http_status=200)
    if "sic" not in payload or type(payload["sic"]) not in (str, int):
        return result(None, "invalid", "invalid_sic", http_status=200)
    code = str(payload["sic"] or "")
    if code and not re.fullmatch(r"[0-9]{1,4}", code):
        return result(None, "invalid", "invalid_sic", http_status=200)
    return result(code, "complete", http_status=200)


def pull(ticker: str, cik: str, yf_fn=_yf_second_source, as_of: str | None = None) -> dict:
    """Pull all financial/insider/tenk data for a company.

    A1 — CIK-first: ticker may be empty when cik is present (pre-listing spinoffs).
    XBRL concept endpoints are CIK-based and always work.
    insider_trades / tenk_sections use ticker for their HTML/edgartools calls;
    they receive the cik fallback so Company() can be constructed from CIK.

    Historical mode filters SEC concepts and filings by as_of. Current SIC,
    ticker validation, insurance classification and second-source checks are skipped.
    Their dated contracts are unavailable, so valuation and backtest buckets abstain.
    The filing-date audit covers observed SEC dates, not complete PIT eligibility.
    """
    d = {"ticker": ticker, "cik": cik,
         "pulled_at": today()}
    if as_of is not None:
        d["as_of"] = as_of
        # FIX 1, reset the as-of filed-date accumulator before the point-in-time cascade. Every
        # as-of _one_concept call below records the max "filed" date of the facts it kept; we read it
        # back after all pulls (combined with the as-of tenk filing date) to emit
        # derived.asof_max_filing_date, the look-ahead audit evidence (asserted <= as_of). Reset is
        # gated on as_of so the live (as_of=None) path never touches the accumulator.
        reset_asof_filed_tracker()
    print(f"  拉财务序列...", file=sys.stderr)
    # v0.3.2 #11: revenue/net-income/OCF probe BOTH us-gaap and ifrs-full so foreign 20-F/40-F
    # filers (whose financials are tagged under ifrs-full) recover SOME data instead of returning
    # blanket-empty financials. us-gaap wins on any shared end-date; IFRS only fills gaps.
    rev = concept_series_with_ifrs(cik, REVENUE_CONCEPTS, IFRS_REVENUE_CONCEPTS, asof=as_of)
    time.sleep(0.2)
    ni = concept_series_with_ifrs(cik, "NetIncomeLoss", IFRS_NET_INCOME_CONCEPTS, asof=as_of); time.sleep(0.2)
    ocf = concept_series_with_ifrs(
        cik, "NetCashProvidedByUsedInOperatingActivities", IFRS_OCF_CONCEPTS, asof=as_of
    ); time.sleep(0.2)
    cash = concept_series(cik, "CashAndCashEquivalentsAtCarryingValue", asof=as_of); time.sleep(0.2)
    shares = _shares_series(cik, asof=as_of); time.sleep(0.2)
    assets = concept_series(cik, "Assets", asof=as_of); time.sleep(0.2)
    equity = concept_series(cik, "StockholdersEquity", asof=as_of); time.sleep(0.2)

    # Phase 2 additions: valuation inputs
    print(f"  拉估值输入序列(债务/EBIT/D&A/CapEx/Goodwill/Intangibles)...", file=sys.stderr)
    debt, debt_source = _debt_series(cik, asof=as_of)
    # The legacy cascade may return liabilities, which cannot establish contractual debt.
    if debt_source == "Liabilities_proxy":
        debt = []
    time.sleep(0.2)
    # P9: EBIT concept cascade. Pull OperatingIncomeLoss first; if absent, _ebit_with_source
    # falls back to pretax-continuing-ops (+interest addback) so EV/EBITDA recovers.
    _op_income = concept_series(cik, EBIT_PRIMARY_CONCEPT, asof=as_of); time.sleep(0.2)
    ebit, ebit_source = _ebit_with_source(cik, _op_income, asof=as_of)
    time.sleep(0.2)
    da, da_source = _da_series(cik, asof=as_of)
    time.sleep(0.2)
    capex_raw = concept_series(cik, CAPEX_CONCEPT, asof=as_of); time.sleep(0.2)
    # CapEx from XBRL is a cash outflow stored as a positive number in PaymentsTo... concept.
    # We keep it positive (absolute value of spend) in the series for transparency.
    capex = capex_raw

    # NAV inputs: goodwill and intangibles (needed for tangible equity calculation)
    goodwill = concept_series(cik, "Goodwill", asof=as_of); time.sleep(0.2)
    intangibles = concept_series(cik, "IntangibleAssetsNetExcludingGoodwill", asof=as_of); time.sleep(0.2)

    # Liabilities remain separate balance-sheet evidence for NAV and distress calculations.
    print("  Pulling liabilities...", file=sys.stderr)
    liabilities = concept_series(cik, "Liabilities", asof=as_of); time.sleep(0.2)
    # C1c: if Assets is empty, try LiabilitiesAndStockholdersEquity as fallback
    if not assets:
        assets = concept_series(cik, "LiabilitiesAndStockholdersEquity", asof=as_of); time.sleep(0.2)

    # de-risk: CORE-4 distress inputs (retained earnings + current assets/liabilities), the
    # remaining Altman Z components. Historical predictive claims require revalidation.
    retained_earnings = concept_series(cik, "RetainedEarningsAccumulatedDeficit", asof=as_of); time.sleep(0.2)
    current_assets = concept_series(cik, "AssetsCurrent", asof=as_of); time.sleep(0.2)
    current_liabilities = concept_series(cik, "LiabilitiesCurrent", asof=as_of); time.sleep(0.2)

    # Current submissions SIC cannot establish historical sector membership.
    if as_of is None:
        sic_code, sic_completion = _sic_observation(cik)
    else:
        sic_code = None
        sic_completion = stage_completion("sec_submissions_sic", 0, work=[
            stage_work("historical_sic", str(cik), status="unavailable",
                       reason="dated_sic_contract_unavailable")])
        d["historical_eligibility"] = {
            "schema_version": 1, "asof": as_of, "status": "unavailable",
            "unavailable_inputs": ["historical_sic", "historical_entity_validation",
                                   "historical_insurance_classification"],
            "skipped_current_inputs": ["submissions_sic", "ticker_validation",
                                       "insurance_concepts", "second_source"],
        }
    d["source_observations"] = {"sic": sic_completion}
    time.sleep(0.2)

    ebitda_periods = paired_annual_sum_evidence(ebit, da)
    latest_ebitda_evidence = ebitda_periods[-1] if ebitda_periods else None
    latest_ebitda = latest_ebitda_evidence["val"] if latest_ebitda_evidence else None
    latest_ocf_val = ocf[-1]["val"] if ocf else None
    latest_capex = capex[-1]["val"] if capex else None
    from _cash_flow_evidence import paired_cash_flow_evidence
    fcf_periods = paired_cash_flow_evidence(ocf, capex)
    latest_fcf_evidence = fcf_periods[-1] if fcf_periods else None
    latest_fcf = latest_fcf_evidence["val"] if latest_fcf_evidence else None
    # Missing or unmatched CapEx remains unavailable; OCF is never labeled qualified FCF.
    fcf_is_ocf_proxy = False

    d["financials"] = {
        "revenue": rev, "net_income": ni, "ocf": ocf, "cash": cash,
        "shares_outstanding": shares, "assets": assets, "equity": equity,
        # Phase 2 additions
        "total_debt": debt,
        "ebit": ebit,
        "dep_amort": da,
        "capex": capex,
        # NAV inputs
        "goodwill": goodwill,
        "intangibles": intangibles,
        # Total liabilities are distinct from contractual debt.
        "liabilities": liabilities,
    }
    # M5, data-quality anomaly detection: flag implausible net_income (XBRL unit anomaly).
    # If |net_income| > revenue * 50 (e.g. $32B net income vs $32M revenue), the XBRL
    # value is almost certainly a unit mis-tag (millions reported in units of 1).
    # We do NOT alter the value; valuation uses OCF, so this is display-only.
    _latest_ni = ni[-1]["val"] if ni else None
    _latest_rev = rev[-1]["val"] if rev else None
    _data_quality_warn = None
    if (_latest_ni is not None and _latest_rev is not None and _latest_rev != 0
            and abs(_latest_ni) > abs(_latest_rev) * 50):
        _data_quality_warn = (
            f"latest_net_income ({_latest_ni/1e6:.1f}M) is implausibly large relative to "
            f"revenue ({_latest_rev/1e6:.1f}M) — possible XBRL unit mis-tag; "
            f"treat net_income with caution; valuation uses OCF which is unaffected."
        )

    # Preserve reported contractual debt; balance-sheet totals cannot fill missing debt.
    _, _debt_stale, _ = _check_debt_quality(debt, assets, equity, liabilities)
    _summed_debt_latest = debt[-1]["val"] if debt else None
    _ev_debt, _debt_truncation_suspected, _debt_trunc_detail = _debt_for_ev(
        _summed_debt_latest, liabilities, equity, assets
    )
    _latest_debt_evidence = debt[-1] if debt else {}
    _debt_evidence_status = (_latest_debt_evidence.get("debt_evidence_status", "unavailable")
                             if _ev_debt is not None else "unavailable")
    _debt_evidence_detail = (_latest_debt_evidence.get("debt_evidence_detail")
                             or _debt_trunc_detail)
    if debt_source == "Liabilities_proxy":
        _debt_evidence_detail = "Only total liabilities were available; contractual debt remains unknown."

    # C1b: wrong-entity guard (ticker→CIK cross-check + financial sanity)
    if as_of is None:
        _wrong_entity_suspected, _wrong_entity_reason = _validate_ticker_entity(
            ticker, cik, rev, shares, ni)
    else:
        _wrong_entity_suspected, _wrong_entity_reason = None, "historical_entity_validation_unavailable"

    # P-B / A4: low_revenue_loss_ratio, early/pre-revenue resource pattern (present-but-tiny
    # revenue + large genuine loss). Advisory label; the >20x EXTREME tier gates buy_eligible.
    _low_rev_loss, _low_rev_loss_extreme, _low_rev_loss_detail = _low_revenue_loss_ratio(rev, ni)

    # Insurance evidence can require financial-sector routing even on another SIC.
    # Apply the SIC-or-multiple-concepts precision rule to avoid stray-tag decisions.
    # The current insurance probe cannot prove classification at a historical date.
    print(f"  探测保险 XBRL 概念(A3)...", file=sys.stderr)
    if as_of is None:
        _insurance_present, _insurance_concept = _insurance_concepts_present(cik, sic_code=sic_code)
    else:
        _insurance_present, _insurance_concept = None, None
    time.sleep(0.2)

    # Read lease-income and asset-fleet evidence once for model suitability.
    # A qualifying lessor can require NAV even below the debt/assets threshold.
    print(f"  探测 lessor / 租赁车队 XBRL 概念(#8)...", file=sys.stderr)
    _lease_income_present = False
    for _lic in LEASE_INCOME_CONCEPTS:
        try:
            if _one_concept(cik, _lic, asof=as_of):
                _lease_income_present = True
                break
        except Exception:
            pass
        time.sleep(0.1)
    _ppe_fleet_val: float | None = None
    _ppe_best_end: str | None = None
    for _pfc in PPE_FLEET_CONCEPTS:
        try:
            _pf_entries = _one_concept(cik, _pfc, asof=as_of)
        except Exception:
            _pf_entries = []
        time.sleep(0.1)
        for _v in _pf_entries:
            if _v.get("val") is not None and (_ppe_best_end is None or _v["end"] >= _ppe_best_end):
                _ppe_best_end = _v["end"]
                _ppe_fleet_val = _v["val"]
    _lessor_asset_heavy_flag, _lessor_detail = _lessor_asset_heavy(
        cik, sic_code, assets,
        lease_income_present=_lease_income_present,
        ppe_fleet_val=_ppe_fleet_val,
        rental_lease_revenue=_lease_income_present,
    )

    # P9: ebit_source tagged by the cascade (None when no EBIT base recovered).
    _ebit_source = ebit_source if ebit else None

    # 10-K sections pulled BEFORE derived so P3 concentration can read the footnote text.
    print(f"  拉 10-K 章节...", file=sys.stderr)
    # A1: tenk_sections uses CIK fallback when ticker absent
    # PIT: as_of restricts the 10-K/20-F/40-F selection to filings filed<=as_of (no look-ahead).
    d["tenk"] = tenk_sections(ticker, cik=cik, as_of=as_of)

    # v0.3.2 #11: foreign-filer un-valuable label. After the us-gaap+ifrs-full cascade, if a
    # 20-F/40-F filer STILL has empty revenue/net-income/OCF, flag foreign_filer_unvaluable so the
    # abstain is explicit (not a silent intrinsic_band_unavailable null). Needs form_used from tenk.
    _foreign_filer_unvaluable_flag, _foreign_filer_detail = _foreign_filer_unvaluable(
        d["tenk"].get("filing_form"), rev, ni, ocf
    )

    # P3: magnitude-based concentration. tenk_sections extracts the magnitudes from the full
    # filing body (the only mechanical source, companyconcept XBRL has no dimensional members);
    # here we read them back and compose the kill/watch flag per the data contract.
    _top_customer_pct = d["tenk"].get("top_customer_pct")
    _top_program_pct = d["tenk"].get("top_program_pct")
    _conc_detail = d["tenk"].get("concentration_detail")
    _conc_flag = _concentration_flag(_top_customer_pct, _top_program_pct)

    # Text-only concentration without an extracted magnitude remains an advisory
    # data-quality label; it does not independently gate eligibility.
    _text_conc = bool(d["tenk"].get("customer_concentration_flag"))
    _concentration_unquantified = _text_conc and (_conc_flag is None)

    # P6: deterministic trajectory + contamination. Revenue carries the slope/accel; OCF is the
    # normalization base the valuation layer averages on (contamination = latest / 5yr-avg).
    # P-A: ni passed so peak_contamination_flag can test latest_net_income<0 (V-shape catch).
    _traj = _trajectory_fields(rev, ocf, ni)

    # A positive trailing cash-flow base can conceal current cash burn. Evaluate
    # that condition separately from the positive-contamination cyclical checks.
    # Use the same qualified annual pairs as valuation for the trailing FCF diagnostic.
    # An incomplete selected period cannot supply a positive normalization base.
    _fcf_window = fcf_periods[-_NORM_YEARS:]
    _norm_fcf_proxy = (
        sum(row["val"] for row in _fcf_window) / len(_fcf_window)
        if _fcf_window and all(row["qualified"] for row in _fcf_window) else None
    )
    _normalization_masks_current_loss_flag = _normalization_masks_current_loss(
        _norm_fcf_proxy, latest_ocf_val, latest_fcf, _traj["contamination_ratio"]
    )

    # P7: second-source sanity band (survivors-only, this runs at the deepdive level, so it
    # respects rate limits). Fetch ONE independent source (yfinance via the injected yf_fn) for
    # total_debt / revenue / shares and cross-check against the SEC-XBRL latest values. The fetch
    # is fully guarded (yf_fn returns None on ANY failure); a None second source leaves
    # cross_source_checked=False / mismatch=False so an absent source NEVER blocks a name.
    print(f"  二源交叉校验(P7 second-source sanity band)...", file=sys.stderr)
    # v0.3.1 #3: ASC842 lease-adjust. SEC contractual debt EXCLUDES operating leases while
    # yfinance's totalDebt INCLUDES capitalized leases, so lease-heavy retail over-fired
    # cross_source_mismatch. Add OperatingLeaseLiability (current+noncurrent) to the SEC debt side
    # BEFORE the >2.5x comparison so both sources are lease-comparable. This affects ONLY the
    # cross-source comparison, not latest_total_debt (EV uses contractual debt).
    _sec_debt_latest = _ev_debt
    print(f"  拉经营租赁负债(ASC842 lease-adjust for cross-source)...", file=sys.stderr)
    _op_lease = _operating_lease_liability(cik, asof=as_of)
    time.sleep(0.2)
    _sec_debt_lease_adj = _sec_debt_latest
    if _op_lease is not None and _sec_debt_latest is not None:
        _sec_debt_lease_adj = _sec_debt_latest + _op_lease
    _sec_shares_latest = shares[-1]["val"] if shares else None
    try:
        _second = yf_fn(ticker) if as_of is None else None
    except Exception as e:
        # Firewall: a second-source fetch failure must NEVER crash the deepdive.
        print(f"  [P7] second-source fetch error (ignored): {e}", file=sys.stderr)
        _second = None
    _cs_checked, _cs_mismatch, _cs_detail = _cross_source_check(
        _sec_debt_lease_adj, _latest_rev, _sec_shares_latest, _second
    )
    _, _debt_source_conflict, _debt_conflict_detail = _cross_source_check(
        _sec_debt_lease_adj, None, None, _second
    )
    if _debt_source_conflict:
        _debt_evidence_status = "conflicting"
        _debt_evidence_detail = _debt_conflict_detail

    # FIX 1, compose derived.asof_max_filing_date (emitted ONLY when as_of is set). Combine the max
    # "filed" date recorded across ALL as-of concept pulls (revenue/ni/ocf/cash/shares/assets/equity/
    # debt/ebit/da/capex/goodwill/intangibles/liabilities/lease-income/PP&E-fleet/operating-lease/
    # IFRS, every cascade routes through _one_concept, which records into the accumulator) with the
    # as-of 10-K/20-F/40-F filing date (tenk). This is the newest filing date that fed ANY value in
    # the point-in-time reconstruction; the look-ahead audit asserts it is <= as_of. None when truly
    # nothing was datable. as_of=None path leaves the field ABSENT (byte-identical live default).
    _asof_max_filing_date = None
    if as_of is not None:
        _concept_max_filed = get_asof_max_filed()
        _tenk_filed = d["tenk"].get("filing_date") or None
        _candidates = [x for x in (_concept_max_filed, _tenk_filed) if x]
        _asof_max_filing_date = max(_candidates) if _candidates else None

    # de-risk: CORE-4 mechanism-based distress rank. distress_kill (score>=3)
    # is ANDed into the kill-flag count (make_report._killflag_count) so a distressed name buckets
    # to AVOID regardless of cheapness. Scope = operating companies; banks/insurers route to
    # financial_sic/abstain upstream and are not graded by this layer.
    _distress = distress_core4(
        latest_ocf_val,
        ebit[-1]["val"] if ebit else None,
        retained_earnings[-1]["val"] if retained_earnings else None,
        equity[-1]["val"] if equity else None,
        assets[-1]["val"] if assets else None,
        current_assets[-1]["val"] if current_assets else None,
        current_liabilities[-1]["val"] if current_liabilities else None,
        liabilities[-1]["val"] if liabilities else None,
    )

    d["derived"] = {
        "revenue_growth_pct": pct_growth(rev),
        "shares_growth_pct": pct_growth(shares),  # 正=稀释
        "latest_revenue": _latest_rev,
        "latest_net_income": _latest_ni,
        "data_quality_warn": _data_quality_warn,
        "latest_ocf": latest_ocf_val,
        "latest_cash": cash[-1]["val"] if cash else None,
        "ocf_ni_divergence": (ni and ocf and ni[-1]["val"] > 0 and ocf[-1]["val"] < 0),
        "runway_periods": (round(cash[-1]["val"] / abs(ocf[-1]["val"]), 1)
                           if (cash and ocf and ocf[-1]["val"] < 0) else None),
        # Phase 2 additions
        # Contractual debt retains its reported value and any evidence uncertainty.
        "latest_total_debt": _ev_debt,
        "debt_source": debt_source,
        "debt_evidence_status": _debt_evidence_status,
        "debt_evidence_detail": _debt_evidence_detail,
        "debt_evidence_uncertain": _debt_evidence_status != "reported",
        "latest_ebit": ebit[-1]["val"] if ebit else None,
        # P9: which concept the EBIT cascade actually used (consumer reads to recover EV/EBITDA)
        "ebit_source": _ebit_source,
        "latest_dep_amort": da[-1]["val"] if da else None,
        "da_source": da_source,
        "latest_capex": latest_capex,
        "latest_ebitda": latest_ebitda,
        "latest_ebitda_evidence": latest_ebitda_evidence,
        "ebitda_periods": ebitda_periods,
        "latest_fcf": latest_fcf,
        "latest_fcf_evidence": latest_fcf_evidence,
        "fcf_periods": fcf_periods,
        "fcf_is_ocf_proxy": fcf_is_ocf_proxy,
        # NAV inputs
        "latest_goodwill": goodwill[-1]["val"] if goodwill else None,
        "latest_intangibles": intangibles[-1]["val"] if intangibles else None,
        # C1a: debt quality flags
        "debt_truncation_suspected": _debt_truncation_suspected,
        "debt_truncation_detail": _debt_trunc_detail,
        "debt_stale": _debt_stale,
        # C1b: wrong-entity flags
        "wrong_entity_suspected": _wrong_entity_suspected,
        "wrong_entity_reason": _wrong_entity_reason,
        # P-B / A4: low_revenue_loss_ratio (advisory label; does NOT flip buy_eligible) +
        # the >20x EXTREME tier (A4) that valuation gates buy_eligible on.
        "low_revenue_loss_ratio": _low_rev_loss,
        "low_revenue_loss_ratio_extreme": _low_rev_loss_extreme,
        "low_revenue_loss_ratio_detail": _low_rev_loss_detail,
        # A3: insurance XBRL concepts present (insurer / insurance-subsidiary holdco). valuation
        # routes these like financial_sic (nav/abstain) and gates buy_eligible off it.
        "insurance_concepts_present": _insurance_present,
        "insurance_concept_matched": _insurance_concept,
        # Qualifying lease-fleet evidence can make FCF capitalization unsuitable
        # independently of the debt/assets cutoff.
        "lessor_asset_heavy": _lessor_asset_heavy_flag,
        "lessor_asset_heavy_detail": _lessor_detail,
        # v0.3.2 #11: foreign_filer_unvaluable, a 20-F/40-F filer whose financials are STILL empty
        # after the us-gaap+ifrs-full cascade. Labels the abstain explicitly (not a silent null).
        "foreign_filer_unvaluable": _foreign_filer_unvaluable_flag,
        "foreign_filer_unvaluable_detail": _foreign_filer_detail,
        # P-G: form_used (10-K/20-F/40-F) for the trust-banner provenance line
        "form_used": d["tenk"].get("filing_form"),
        # C2: SIC code for financial-sector routing in valuation
        "sic": sic_code,
        # P3: concentration (magnitude-based; replaces the substring detector)
        "top_customer_pct": _top_customer_pct,
        "top_program_pct": _top_program_pct,
        "concentration_flag": _conc_flag,
        "concentration_detail": _conc_detail,
        # A2: text-conc True but magnitude null (text-only/pre-XBRL). Advisory; does NOT gate.
        "concentration_unquantified": _concentration_unquantified,
        # P6: trajectory + contamination (deterministic, from the multiyear series)
        "rev_slope_sign": _traj["rev_slope_sign"],
        "rev_accel_sign": _traj["rev_accel_sign"],
        "latest_below_avg": _traj["latest_below_avg"],
        "contamination_ratio": _traj["contamination_ratio"],
        "fundamental_decline_flag": _traj["fundamental_decline_flag"],
        # P-A: V-shape value-trap catch (independent of rev_slope_sign)
        "peak_contamination_flag": _traj["peak_contamination_flag"],
        # Preserve the current-loss normalization diagnostic and its qualified
        # annual cash-flow base for downstream eligibility and inspection.
        "normalization_masks_current_loss": _normalization_masks_current_loss_flag,
        "normalized_fcf_proxy": _norm_fcf_proxy,
        # P7: second-source sanity band (yfinance vs SEC XBRL on debt/revenue/shares). A gross
        # disagreement (>2.5x) means the single SEC value cannot be trusted; valuation ANDs
        # (not cross_source_mismatch) into buy_eligible. Absent second source -> checked=False,
        # mismatch=False (NEVER a false block). DATA-INTEGRITY gate, not a between-filings signal.
        "cross_source_checked": _cs_checked,
        "cross_source_mismatch": _cs_mismatch,
        "cross_source_detail": _cs_detail,
        # CORE-4 is a four-flag policy score. Its historical intervals are unvalidated.
        "distress_score": _distress["distress_score"],
        "distress_flags": _distress["distress_flags"],
        "distress_kill": _distress["distress_kill"],
        "distress_altman_z": _distress["distress_altman_z"],
        "latest_retained_earnings": retained_earnings[-1]["val"] if retained_earnings else None,
        "latest_current_assets": current_assets[-1]["val"] if current_assets else None,
        "latest_current_liabilities": current_liabilities[-1]["val"] if current_liabilities else None,
    }
    # FIX 1, emit asof_max_filing_date ONLY under as_of (the look-ahead audit reads it; harness
    # asserts <= as_of). Added AFTER the dict literal + gated on as_of so the live (as_of=None)
    # derived block is byte-identical to the pre-FIX output (the key is simply absent).
    if as_of is not None:
        d["derived"]["asof_max_filing_date"] = _asof_max_filing_date
    print(f"  拉内部人交易...", file=sys.stderr)
    # A1: insider_trades queries openinsider by ticker; if no ticker, skip gracefully.
    # PIT: the openinsider screener returns CURRENT/recent rows and is not point-in-time-able for
    # free. Under as_of we MUST NOT inject current insider activity into a backtest cell (look-ahead
    # / survivorship leak), so insider is skipped with an explicit note rather than silently using
    # present-day data. A backtest BUY stays anchored to filing-derived fundamentals only.
    if as_of is not None:
        d["insider"] = {"available": False, "note": "as_of_pit_no_insider"}
    elif ticker:
        d["insider"] = insider_trades(ticker, cik=cik)
        time.sleep(0.3)
    else:
        d["insider"] = {"available": False, "note": "no_ticker_pre_listing"}

    # iter4 P15/P16/P17, DIAGNOSTIC-ONLY between-filings side-channel (firewall, design §5 Q2).
    # The "signals" namespace is a TOP-LEVEL SIBLING of "derived", NEVER nested inside derived ,
    # so valuation.py / the buy_eligible composite / the BUY trigger can never read a signals.*
    # field. signals.py.compute_signals is designed never to raise (it returns a partial dict with
    # its own signals_error), but we still guard the import + call here so a missing/broken
    # signals.py can never crash the deepdive: on ANY error we set signals.signals_error and
    # continue. A BUY stays anchored to T1 filing-derived valuation + zero kill-flags only.
    print(f"  计算 T2 诊断信号(side-channel, diagnostic-only)...", file=sys.stderr)
    if as_of is not None:
        # PIT: the diagnostic side-channel reads CURRENT price/ownership (not point-in-time-able for
        # free). It never affects buy (firewall), but in a backtest cell it would carry present-day
        # data, so skip it under as_of with an explicit diagnostic-only stub. Placement contract
        # (top-level sibling of derived, never inside derived) is preserved.
        d["signals"] = {
            "signals_error": "skipped_under_as_of_pit",
            "signals_meta": {"diagnostic_only": True, "never_affects_buy": True},
        }
        return d
    try:
        from signals import compute_signals  # lazy import, never gate the deepdive on it
        d["signals"] = compute_signals(ticker, cik, d["derived"])
    except Exception as e:
        # Firewall: a signals failure must NEVER crash the deepdive. Attach a diagnostic-only
        # stub that records the error and re-states the never-affects-buy invariant.
        d["signals"] = {
            "signals_error": f"{type(e).__name__}:{e}",
            "signals_meta": {"diagnostic_only": True, "never_affects_buy": True},
        }
    return d


_IDENTITY_KEYS = ("input_index", "ticker", "cik", "band")
_BANDS = {"deep", "watch", "large", "unknown"}
_SKIP_BANDS = {"watch", "large"}


def _identity(row):
    return {key: row[key] for key in _IDENTITY_KEYS}


def _validated_rows(rows, *, bound, require_pair=True):
    """Validate the whole cohort before exclusions or provider initialization."""
    if not isinstance(rows, list):
        raise ValueError("Deep-dive candidates must be a JSON list")
    indexed, labels = set(), set()
    validated = []
    for position, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError("Deep-dive candidate must be an object")
        ticker, cik = row.get("ticker"), row.get("cik")
        if (not isinstance(ticker, str) or not isinstance(cik, str)
                or (ticker and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}", ticker))
                or (cik and not re.fullmatch(r"[0-9]{1,10}", cik))
                or not (ticker or cik) or not isinstance(row.get("band"), str)
                or row["band"] not in _BANDS):
            raise ValueError("Deep-dive candidate identity or band is invalid")
        if bound and require_pair and not (ticker and cik):
            raise ValueError("Bound survivors require both ticker and CIK")
        index = row.get("input_index") if bound else row.get("input_index", position)
        if (type(index) is not int or index < 0 or index in indexed
                or (not bound and index != position)):
            raise ValueError("Deep-dive input index is invalid or duplicated")
        label = (ticker or f"CIK{cik}").upper()
        if label in labels:
            raise ValueError("Deep-dive output identity is duplicated")
        for key in ("name", "theme", "theme_slug", "horizon", "event_type", "catalyst"):
            if key in row and row[key] is not None and not isinstance(row[key], str):
                raise ValueError(f"Deep-dive candidate {key} must be text")
        for key in ("mktcap", "health_score", "killflag_count"):
            value = row.get(key)
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                raise ValueError(f"Deep-dive candidate {key} must be finite")
        indexed.add(index)
        labels.add(label)
        validated.append({**row, "input_index": index})
    return validated


def _binding(path):
    path = Path(path)
    payload = path.read_bytes()
    return {"artifact": path.name, "artifact_bytes": len(payload),
            "artifact_sha256": hashlib.sha256(payload).hexdigest(),
            "run_dir": str(path.resolve().parent)}


def _bound_path(run_dir, binding):
    if not isinstance(binding, dict):
        raise ValueError("Missing artifact binding")
    name = binding.get("artifact")
    if (not isinstance(name, str) or not name or name in {".", ".."}
            or Path(name).name != name or "/" in name or "\\" in name):
        raise ValueError("Bound artifact must name one file in the run")
    path = Path(run_dir) / name
    if _binding(path) != binding:
        raise ValueError("Bound artifact bytes or run directory changed")
    return path


def _data_input(path):
    path = Path(path)
    event_bound = path.name == "candidates_event_admitted.json"
    bound = event_bound or path.name == "candidates_gate2_survivors.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    rows = _validated_rows(raw, bound=bound, require_pair=not event_bound)
    receipt = read_stage_receipt(path, len(rows))
    if receipt["status"] == "invalid":
        raise ValueError("Candidate receipt is invalid")
    reasons = []
    if event_bound:
        from _event_admission import read_event_admission
        expected, expected_receipt = read_event_admission(path.parent)
        if raw != expected or receipt != expected_receipt:
            raise ValueError("Event input disagrees with source and cheap-pass evidence")
    elif bound:
        from run_theme import read_gate2_results
        all_rows, gate_receipt = read_gate2_results(path.parent)
        expected = [row for row in all_rows if row["judgment_status"] == "complete"
                    and row["theme_fit"] in {"pure_play", "partial"}]
        expected_receipt = stage_completion("gate2_survivors", len(expected), upstream=[gate_receipt])
        expected_receipt["input"] = gate_receipt["input"]
        if raw != expected or any(receipt.get(key) != value for key, value in expected_receipt.items()):
            raise ValueError("Survivors or their receipt disagree with bound Gate2 outcomes")
    elif rows:
        reasons.append("unbound_gate2_input")
    if any(row["band"] == "unknown" for row in rows):
        reasons.append("unresolved_candidate_band")
    completion = stage_completion("deepdive_input", len(rows), upstream=[receipt], reasons=reasons)
    return rows, _binding(path), completion


def _fresh(path):
    path = Path(path)
    if path.exists() or stage_receipt_path(path).exists():
        raise FileExistsError(f"Existing output {path.name}; use a new run directory")
    return prepare_stage_output(path)


def _write_json(path, payload, completion):
    path = _fresh(path)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, ensure_ascii=False, allow_nan=False)
    write_stage_receipt(path, completion)
    return read_stage_receipt(path, completion["row_count"])


def _date(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Date must be YYYY-MM-DD")
    return value


def _data_path(run_dir, row, pull_date):
    label = row["ticker"] or f"CIK{row['cik']}"
    return Path(run_dir) / f"deepdive_{label}_{_date(pull_date)}.json"


def _data_completion(data, identity, binding, upstream):
    """Describe observed payloads without treating a swallowed source error as success."""
    if not isinstance(data, dict):
        raise ValueError("Deep-dive pull must return an object")
    source_upstream = [upstream]
    if data.get("status") == "ERROR":
        work = [stage_work("deepdive_pull", status="unavailable", reason="pull_failed")]
        reasons = ["pull_failed"]
    else:
        work = []
        financials = data.get("financials")
        if not isinstance(financials, dict):
            raise ValueError("Deep-dive financials must be an object")
        if not isinstance(data.get("derived"), dict):
            raise ValueError("Deep-dive derived observations must be an object")
        for name in ("revenue", "net_income", "ocf", "cash", "shares_outstanding",
                     "assets", "equity", "total_debt", "ebit", "dep_amort", "capex",
                     "goodwill", "intangibles", "liabilities"):
            values = financials.get(name)
            observed = isinstance(values, list) and bool(values) and all(
                isinstance(v, dict) and type(v.get("val")) in (int, float)
                and math.isfinite(v["val"]) and isinstance(v.get("end"), str)
                for v in values)
            work.append(stage_work("observed_financial_series", name,
                status="complete" if observed else "unavailable",
                reason="" if observed else "no_observed_values"))
        for name in ("tenk", "insider"):
            section = data.get(name)
            observed = isinstance(section, dict) and section.get("available") is True and not section.get("error")
            work.append(stage_work(name, status="complete" if observed else "unavailable",
                                   reason="" if observed else "source_unavailable"))
        reasons = []
        tenk = data.get("tenk")
        if isinstance(tenk, dict) and "ambiguous_concentration_clause" in (tenk.get("concentration_detail") or ""):
            reasons.append("concentration_ambiguous")
        observations = data.get("source_observations", {})
        if not isinstance(observations, dict):
            raise ValueError("Deep-dive source observations must be an object")
        for name, stage, reason in (
            ("financials", "sec_financial_observations", "financial_source_completion_unobserved"),
            ("sic", "sec_submissions_sic", "sic_source_completion_unobserved"),
        ):
            observation = observations.get(name)
            if observation is None:
                reasons.append(reason)
                continue
            if (not isinstance(observation, dict) or observation.get("schema") != "smallcap.stage.v1"
                    or observation.get("stage") != stage
                    or observation.get("status") not in {"complete", "partial", "unavailable", "invalid"}):
                raise ValueError("Deep-dive source completion is invalid")
            source_upstream.append(observation)
            if name == "financials" and not observation.get("upstream"):
                reasons.append(reason)
    completion = stage_completion("deepdive_data", 1, work=work, upstream=source_upstream, reasons=reasons)
    completion["input_identity"] = identity
    completion["input"] = binding
    return completion


def _write_error_artifact(label, ticker, cik, exc, *, out, identity, binding, upstream):
    """Persist the failure and its partial receipt; a persistence error must propagate."""
    data = {"ticker": ticker, "cik": cik, "label": label, "pulled_at": today(),
            "status": "ERROR", "error_type": type(exc).__name__, "error": str(exc)}
    completion = _data_completion(data, identity, binding, upstream)
    receipt = _write_json(out, data, completion)
    return {**identity, "data_status": "error", "artifact": out.name}, receipt


def _pull_and_save(ticker, cik, *, out, identity, binding, upstream, init_error=None):
    """Retain original input identity even when the legacy CIK-first path resolves a symbol."""
    try:
        if init_error is not None:
            raise init_error
        if not cik:
            cik = str(Company(ticker).cik)
            if not re.fullmatch(r"[0-9]{1,10}", cik):
                raise ValueError("Resolved CIK is invalid")
        if not ticker:
            try:
                resolved = Company(int(cik)).tickers
                ticker = resolved[0] if resolved else ""
            except Exception:
                # A CIK-only issuer remains usable, with a partial data receipt.
                ticker = ""
            if ticker and (not isinstance(ticker, str) or
                           not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}", ticker)):
                raise ValueError("Resolved ticker is invalid")
        with _dc.concept_observations() as observation:
            data = pull(ticker, cik)
        if not isinstance(data, dict) or data.get("ticker") != ticker or data.get("cik") != cik:
            raise ValueError("Pull returned a different issuer")
        source_observations = data.setdefault("source_observations", {})
        if not isinstance(source_observations, dict):
            raise ValueError("Deep-dive source observations must be an object")
        source_observations["financials"] = observation.completion(row_count=1)
        completion = _data_completion(data, identity, binding, upstream)
    except Exception as exc:
        label = identity["ticker"] or f"CIK{identity['cik']}"
        return _write_error_artifact(label, ticker, cik, exc, out=out, identity=identity,
                                     binding=binding, upstream=upstream)
    # Persistence is outside the provider exception handler.
    receipt = _write_json(out, data, completion)
    return {**identity, "data_status": completion["status"], "artifact": out.name}, receipt


def _batch_completion(rows, receipts, binding, upstream):
    work = [stage_work("deepdive_input", str(row["input_index"]),
                      status="complete" if row["data_status"] == "skipped" else row["data_status"]
                      if row["data_status"] in {"complete", "partial"} else "unavailable",
                      reason="excluded_band" if row["data_status"] == "skipped" else "")
            for row in rows]
    completion = stage_completion("deepdive_data_results", len(rows),
                                  work=work, upstream=[upstream, *receipts])
    completion["input"] = binding
    return completion


def run_batch(candidates_path, *, pull_date=None):
    """Write one immutable outcome per input; validate even excluded rows first."""
    candidates_path = Path(candidates_path)
    rows, binding, upstream = _data_input(candidates_path)
    pull_date = _date(pull_date or today())
    output = _fresh(candidates_path.parent / "deepdive_data_results.json")
    for row in rows:
        if row["band"] not in _SKIP_BANDS:
            _fresh(_data_path(candidates_path.parent, row, pull_date))
    init_error = None
    if any(row["band"] not in _SKIP_BANDS for row in rows):
        try:
            init_edgar()
        except Exception as exc:
            init_error = exc
    outcomes, receipts = [], []
    for row in rows:
        identity = _identity(row)
        if row["band"] in _SKIP_BANDS:
            outcomes.append({**identity, "data_status": "skipped", "artifact": None})
            continue
        outcome, receipt = _pull_and_save(row["ticker"], row["cik"],
            out=_data_path(candidates_path.parent, row, pull_date),
            identity=identity, binding=binding, upstream=upstream, init_error=init_error)
        outcomes.append(outcome)
        receipts.append(receipt)
    completion = _batch_completion(outcomes, receipts, binding, upstream)
    _write_json(output, {"schema": "smallcap.deepdive.data.v1", "input": binding,
                         "pull_date": pull_date, "all": outcomes}, completion)
    return output, completion


def _read_data_results(candidates_path):
    rows, binding, upstream = _data_input(candidates_path)
    path = Path(candidates_path).parent / "deepdive_data_results.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(payload, dict) or payload.get("schema") != "smallcap.deepdive.data.v1"
            or payload.get("input") != binding or not isinstance(payload.get("all"), list)
            or len(payload["all"]) != len(rows)):
        raise ValueError("Deep-dive data results are not bound to all inputs")
    pull_date = _date(payload.get("pull_date"))
    receipts, candidates = [], []
    for row, outcome in zip(rows, payload["all"]):
        if not isinstance(outcome, dict) or any(outcome.get(key) != row[key] for key in _IDENTITY_KEYS):
            raise ValueError("Deep-dive data result identity changed")
        candidate = {**row, "data_status": outcome.get("data_status"), "json_path": None,
                     "data_artifact": None}
        if row["band"] in _SKIP_BANDS:
            if outcome.get("data_status") != "skipped" or outcome.get("artifact") is not None:
                raise ValueError("Excluded input must have an explicit skipped outcome")
        else:
            artifact = _data_path(path.parent, row, pull_date)
            if outcome.get("artifact") != artifact.name:
                raise ValueError("Deep-dive artifact name does not match its input")
            data = json.loads(artifact.read_text(encoding="utf-8"))
            receipt = read_stage_receipt(artifact, 1)
            expected = _data_completion(data, _identity(row), binding, upstream)
            status = "error" if data.get("status") == "ERROR" else expected["status"]
            if (outcome.get("data_status") != status
                    or any(receipt.get(key) != value for key, value in expected.items())):
                raise ValueError("Deep-dive receipt disagrees with its input or observations")
            receipts.append(receipt)
            candidate.update(json_path=str(artifact.resolve()), data_artifact=_binding(artifact))
        candidates.append(candidate)
    expected = _batch_completion(payload["all"], receipts, binding, upstream)
    receipt = read_stage_receipt(path, len(rows))
    if any(receipt.get(key) != value for key, value in expected.items()):
        raise ValueError("Deep-dive aggregate receipt is missing or inconsistent")
    return candidates, binding, path, receipt


def _fanout_request(candidates_path, verdict_date):
    candidates, binding, data_path, upstream = _read_data_results(candidates_path)
    verdict_date = _date(verdict_date)
    for row in candidates:
        label = row["ticker"] or f"CIK{row['cik']}"
        row["valuation_path"] = str((data_path.parent / f"valuation_{label}_{verdict_date}.json").resolve())
    request = {"schema": "smallcap.deepdive.request.v1", "input": binding,
               "request_path": str((data_path.parent / "deepdive_request.json").resolve()),
               "data_results": _binding(data_path), "verdict_date": verdict_date,
               "candidates": candidates, "completion": upstream}
    canonical = json.dumps(request, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")
    request["request_id"] = hashlib.sha256(canonical).hexdigest()
    return request


def prepare_fanout_request(candidates_path, verdict_date):
    """Prepare bound work for the configured host; this function does not invoke a model."""
    candidates_path = Path(candidates_path)
    request = _fanout_request(candidates_path, verdict_date)
    completion = stage_completion("deepdive_request", len(request["candidates"]),
                                  upstream=[request["completion"]])
    completion.update(input=request["input"], request_id=request["request_id"])
    out = candidates_path.parent / "deepdive_request.json"
    _write_json(out, request, completion)
    return out


def _read_fanout_request(request_path):
    request_path = Path(request_path)
    request = json.loads(request_path.read_text(encoding="utf-8"))
    if not isinstance(request, dict) or request.get("schema") != "smallcap.deepdive.request.v1":
        raise ValueError("Deep-dive request schema is invalid")
    candidates_path = _bound_path(request_path.parent, request.get("input"))
    expected = _fanout_request(candidates_path, request.get("verdict_date"))
    if request != expected or request.get("request_path") != str(request_path.resolve()):
        raise ValueError("Deep-dive request no longer matches its inputs")
    receipt = read_stage_receipt(request_path, len(request["candidates"]))
    expected_receipt = stage_completion("deepdive_request", len(request["candidates"]),
                                        upstream=[request["completion"]])
    expected_receipt.update(input=request["input"], request_id=request["request_id"])
    if any(receipt.get(key) != value for key, value in expected_receipt.items()):
        raise ValueError("Deep-dive request receipt is missing or invalid")
    return request, receipt


def _valuation_completion(row, request, request_receipt, *, failed=False):
    completion = stage_completion("deepdive_valuation", 1,
        work=[stage_work("compute_valuation", status="unavailable" if failed else "complete",
                         reason="valuation_failed" if failed else "")],
        upstream=[request_receipt], reasons=["valuation_failed"] if failed else [])
    completion.update(input_identity=_identity(row), input=row["data_artifact"],
                      candidate_input=request["input"], request_id=request["request_id"])
    return completion


def prepare_valuation_artifact(request_path, input_index):
    """Use the existing valuation policy and market-cap lookup without rewriting sealed data."""
    request, request_receipt = _read_fanout_request(request_path)
    rows = [row for row in request["candidates"] if row["input_index"] == input_index]
    if type(input_index) is not int or len(rows) != 1:
        raise ValueError("Valuation input index is not in the bound request")
    row = rows[0]
    if row["band"] in _SKIP_BANDS or row["data_status"] == "error":
        raise ValueError("Valuation requires a usable requested data artifact")
    source = _bound_path(Path(request_path).parent, row["data_artifact"])
    data = json.loads(source.read_text(encoding="utf-8"))
    output = _fresh(Path(row["valuation_path"]))
    failed = False
    try:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,19}", row["ticker"]):
            raise ValueError("Valuation requires a plain ticker symbol")
        from valuation import _get_market_cap, _val_cfg, compute_valuation
        init_edgar()
        market_cap, market_cap_source = _get_market_cap(row["ticker"].upper(), None)
        if market_cap is None:
            raise ValueError("Valuation market cap is unavailable")
        block = compute_valuation(data, market_cap, _val_cfg())
        if not isinstance(block, dict) or block.get("ticker") != row["ticker"]:
            raise ValueError("Valuation returned a different issuer")
        block["market_cap_source"] = market_cap_source
    except Exception as exc:
        failed = True
        block = {"ticker": row["ticker"], "status": "ERROR", "error_code": "valuation_failed",
                 "error_type": type(exc).__name__, "error": str(exc)}
    # Detect any unexpected writer inside the reused valuation path before publishing.
    if _binding(source) != row["data_artifact"]:
        raise ValueError("Valuation modified the sealed source artifact")
    completion = _valuation_completion(row, request, request_receipt, failed=failed)
    _write_json(output, block, completion)
    return output, completion


def _valuation_report_error(report, block):
    """Bind mechanical report fields to the valuation while preserving analyst ratings."""
    evidence = report.get("eligibility", {})
    eligible = block.get("buy_eligible")
    if (type(eligible) is not bool or report.get("mos_basis") != block.get("mos_basis")
            or evidence.get("buy_eligible") is not eligible):
        return "report_valuation_eligibility_mismatch"
    field = {"fcf_cap": "margin_of_safety_pct", "nav": "nav_margin_of_safety_pct"}.get(block["mos_basis"])
    ratio = block.get(field) if field else None
    try:
        if ratio is not None and (type(ratio) not in (int, float) or not math.isfinite(ratio)):
            return "invalid_valuation_mos"
        expected = ratio * 100 if ratio is not None else None
        if expected is not None and not math.isfinite(expected):
            return "invalid_valuation_mos"
        actual = evidence.get("active_mos_pct")
        if expected is None:
            matches = actual is None
        else:
            matches = (type(actual) in (int, float) and math.isfinite(actual)
                       and math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-8))
    except (OverflowError, TypeError, ValueError):
        return "invalid_valuation_mos"
    return None if matches else "report_valuation_mos_mismatch"


def _valuation_error(row, request, request_receipt, *, report=None):
    path = Path(row["valuation_path"])
    try:
        block = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "missing_valuation"
    except (OSError, ValueError):
        return "invalid_valuation"
    if not isinstance(block, dict) or block.get("ticker") != row["ticker"]:
        return "invalid_valuation"
    failed = block.get("status") == "ERROR"
    receipt = read_stage_receipt(path, 1)
    expected = _valuation_completion(row, request, request_receipt, failed=failed)
    if any(receipt.get(key) != value for key, value in expected.items()):
        return "invalid_valuation_receipt"
    if failed:
        return "valuation_failed"
    if not isinstance(block.get("mos_basis"), str) or block["mos_basis"] not in {"fcf_cap", "nav", "abstain"}:
        return "invalid_valuation"
    return _valuation_report_error(report, block) if report is not None else None


def _report_eligibility(report, parsed):
    """Validate the frozen BUY policy without replacing the analyst's decision."""
    evidence = report.get("eligibility")
    if (not isinstance(evidence, dict) or set(evidence) != {
            "buy_eligible", "active_mos_pct", "tier3_load_bearing"}
            or type(evidence["buy_eligible"]) is not bool
            or type(evidence["tier3_load_bearing"]) is not bool):
        raise ValueError("Structured report eligibility is missing or invalid")
    active = evidence["active_mos_pct"]
    if active is not None and (type(active) not in (int, float) or not math.isfinite(active)):
        raise ValueError("Structured active MoS must be finite or null")
    if (evidence["buy_eligible"] != parsed["buy_eligible"]
            or active != parsed["mos_pct"]):
        raise ValueError("Structured eligibility disagrees with the rating block")
    if report["rating"] == "\u4e70\u5165" and (
            report["mos_basis"] not in {"fcf_cap", "nav"} or active is None or active < 30
            or evidence["buy_eligible"] is not True or evidence["tier3_load_bearing"]
            or parsed["killflag_count"] != 0):
        raise ValueError("BUY requires the frozen MoS/NAV eligibility rule; catalyst is not a waiver")


def _validated_report(report, row, verdict_date):
    """Require the host schema and one explicit decision block; never invent a rating."""
    required = {"ticker", "rating", "confidence", "one_liner", "is_misrecall", "top_long",
                "top_short", "killflag_notes", "margin_of_safety_pct", "mos_basis", "catalyst", "eligibility", "report_md"}
    if (not isinstance(report, dict) or not required <= set(report)
            or set(report) - required - {"theme_fit"}):
        raise ValueError("Deep-dive report schema is invalid")
    if (report["ticker"] != row["ticker"] or report["rating"] not in {"买入", "观察", "避开"}
            or type(report["confidence"]) is not int or not 0 <= report["confidence"] <= 100
            or type(report["is_misrecall"]) is not bool
            or report["mos_basis"] not in {"fcf_cap", "nav", "abstain"}
            or ("theme_fit" in report and report["theme_fit"] not in {"pure_play", "partial", "misrecall"})):
        raise ValueError("Deep-dive report identity or decision fields are invalid")
    for key in ("one_liner", "top_long", "top_short", "killflag_notes", "report_md"):
        if not isinstance(report[key], str) or not report[key].strip():
            raise ValueError("Deep-dive report text is missing")
    mos, catalyst = report["margin_of_safety_pct"], report["catalyst"]
    if mos is not None and (type(mos) not in (int, float) or not math.isfinite(mos)):
        raise ValueError("Deep-dive margin of safety must be finite or null")
    if catalyst is not None and (not isinstance(catalyst, str) or not catalyst.strip()):
        raise ValueError("Deep-dive catalyst must be text or null")
    blocks = re.findall(r"^" + r"\x60{3}rating\s*\n(.*?)^\x60{3}\s*$",
                        report["report_md"], re.M | re.S)
    if len(blocks) != 1:
        raise ValueError("Deep-dive report requires exactly one rating block")
    fields = {}
    for line in blocks[0].splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            key = key.strip().lower()
            if key in fields:
                raise ValueError("Duplicate rating field")
            fields[key] = value.split("#", 1)[0].strip()
    if (not {"rating", "confidence", "verdict_date", "mos_basis", "mos_pct",
             "buy_eligible", "killflag_count"} <= set(fields)
            or fields["buy_eligible"].lower() not in {"true", "false"}
            or not re.fullmatch(r"[0-9]+", fields["killflag_count"])
            or not re.fullmatch(r"[0-9]+", fields["confidence"])
            or fields["rating"] != report["rating"] or fields["mos_basis"] != report["mos_basis"]):
        raise ValueError("Deep-dive report decision contract is unfinished")
    count_digits = fields["killflag_count"].lstrip("0") or "0"
    if (len(count_digits) > 16
            or (len(count_digits) == 16 and count_digits > "9007199254740991")):
        raise OverflowError("Deep-dive report kill-flag count is not a safe integer")
    if fields["mos_pct"] != "null":
        try:
            finite_mos = math.isfinite(float(fields["mos_pct"]))
        except ValueError:
            finite_mos = False
        if not finite_mos:
            raise ValueError("Deep-dive report margin of safety is unfinished")
    from finalize_run import parse_rating_block
    parsed = parse_rating_block(report["report_md"])
    if (parsed["rating"] != report["rating"] or parsed["confidence"] != report["confidence"]
            or parsed["mos_basis"] != report["mos_basis"] or parsed["verdict_date"] != verdict_date
            or (report["mos_basis"] == "fcf_cap" and parsed["mos_pct"] != mos)):
        raise ValueError("Deep-dive report block disagrees with its structured decision")
    _report_eligibility(report, parsed)
    return report


def _fanout_rows(candidates, outcomes, verdict_date):
    if not isinstance(outcomes, list):
        raise ValueError("Deep-dive result must contain an all list")
    requested = {row["input_index"]: row for row in candidates}
    indexed = {}
    for outcome in outcomes:
        if not isinstance(outcome, dict):
            raise ValueError("Deep-dive outcome must be an object")
        index = outcome.get("input_index")
        if type(index) is not int or index not in requested or index in indexed:
            raise ValueError("Deep-dive outcome index is invalid or duplicated")
        row = requested[index]
        if any(outcome.get(key) != row[key] for key in _IDENTITY_KEYS):
            raise ValueError("Deep-dive outcome identity or band changed")
        status = outcome.get("report_status")
        if row["band"] in _SKIP_BANDS:
            if status != "skipped" or outcome.get("report") is not None:
                raise ValueError("Excluded input cannot carry a report")
        elif status == "complete":
            if row["data_status"] == "error":
                raise ValueError("Failed data pull cannot produce a completed report")
            try:
                _validated_report(outcome.get("report"), row, verdict_date)
            except OverflowError:
                indexed[index] = {**_identity(row), "report_status": "error",
                                  "error_code": "invalid_agent_result"}
                continue
        elif status == "error":
            if (outcome.get("report") is not None or not isinstance(outcome.get("error_code"), str)
                    or not re.fullmatch(r"[a-z][a-z0-9_]{0,79}", outcome["error_code"])):
                raise ValueError("Deep-dive error outcome is invalid")
        else:
            raise ValueError("Deep-dive report status is invalid")
        indexed[index] = {**_identity(row), "report_status": status}
        if status == "complete":
            indexed[index]["report"] = outcome["report"]
        elif status == "error":
            indexed[index]["error_code"] = outcome["error_code"]
    for index, row in requested.items():
        if index not in indexed:
            indexed[index] = {**_identity(row), "report_status": "error", "error_code": "missing_result"}
    return [indexed[row["input_index"]] for row in candidates]


def persist_fanout_result(request_path, result_path):
    """Validate the whole result before writing immutable reports and all-input outcomes."""
    request_path, result_path = Path(request_path), Path(result_path)
    request, request_receipt = _read_fanout_request(request_path)
    result = json.loads(result_path.read_text(encoding="utf-8"))
    if (not isinstance(result, dict) or result.get("schema") != "smallcap.deepdive.result.v1"
            or result.get("input") != request["input"] or result.get("request_id") != request["request_id"]):
        raise ValueError("Deep-dive result is not bound to this request")
    rows = _fanout_rows(request["candidates"], result.get("all"), request["verdict_date"])
    candidates = {row["input_index"]: row for row in request["candidates"]}
    for row in rows:
        if row["report_status"] == "complete":
            error = _valuation_error(candidates[row["input_index"]], request, request_receipt,
                                     report=row["report"])
            if error:
                row.pop("report")
                row.update(report_status="error", error_code=error)
            else:
                row["valuation_artifact"] = _binding(Path(candidates[row["input_index"]]["valuation_path"]))
    output = _fresh(request_path.parent / "deepdive_fanout_results.json")
    report_paths = {}
    for row in rows:
        if row["report_status"] == "complete":
            label = row["ticker"] or f"CIK{row['cik']}"
            report_paths[row["input_index"]] = _fresh(request_path.parent / f"report_{label}.md")
    reports = []
    for row in rows:
        if row["report_status"] != "complete":
            continue
        path = report_paths[row["input_index"]]
        with path.open("x", encoding="utf-8") as stream:
            stream.write(row["report"]["report_md"])
        receipt = stage_completion("deepdive_report", 1,
            work=[stage_work("agent_report")], upstream=[request_receipt])
        receipt.update(input_identity=_identity(row), input=request["input"],
                       request_id=request["request_id"], valuation_artifact=row["valuation_artifact"])
        write_stage_receipt(path, receipt)
        reports.append(path)
    work = [stage_work("agent_report", str(row["input_index"]),
                       status="complete" if row["report_status"] in {"complete", "skipped"} else "unavailable",
                       reason=row.get("error_code", "")) for row in rows]
    completion = stage_completion("deepdive_fanout", len(rows), work=work, upstream=[request_receipt])
    completion.update(input=request["input"], request_id=request["request_id"],
                      request_artifact=_binding(request_path), result_artifact=_binding(result_path))
    _write_json(output, {"schema": "smallcap.deepdive.persisted.v1", "input": request["input"],
                        "request_id": request["request_id"], "all": rows}, completion)
    return output, reports, completion


def main():
    ap = argparse.ArgumentParser(description="Pull deep-dive data or prepare/ingest configured-host work.")
    modes = ap.add_mutually_exclusive_group()
    modes.add_argument("--candidates", default="", help="Candidate JSON; outputs stay in its run directory")
    modes.add_argument("--prepare-fanout", default="", metavar="CANDIDATES")
    modes.add_argument("--fanout-request", default="", metavar="REQUEST")
    modes.add_argument("--valuation-request", default="", metavar="REQUEST")
    ap.add_argument("--input-index", type=int, help="Original input index for --valuation-request")
    ap.add_argument("--fanout-result", default="", metavar="RESULT")
    ap.add_argument("--verdict-date", default="", help="Explicit decision date for --prepare-fanout")
    ap.add_argument("--ticker", default="")
    ap.add_argument("--cik", default="")
    args = ap.parse_args()
    if args.fanout_result and not args.fanout_request:
        ap.error("--fanout-result requires --fanout-request")
    if (args.candidates or args.prepare_fanout or args.fanout_request or args.valuation_request) and (args.ticker or args.cik):
        ap.error("Single-company identity cannot be combined with a batch mode")
    try:
        if args.valuation_request:
            if args.input_index is None:
                ap.error("--valuation-request requires --input-index")
            path, completion = prepare_valuation_artifact(Path(args.valuation_request), args.input_index)
        elif args.prepare_fanout:
            if not args.verdict_date:
                ap.error("--prepare-fanout requires --verdict-date")
            path = prepare_fanout_request(Path(args.prepare_fanout), args.verdict_date)
            payload = json.loads(path.read_text(encoding="utf-8"))
            completion = read_stage_receipt(path, len(payload["candidates"]))
        elif args.fanout_request:
            if not args.fanout_result:
                ap.error("--fanout-request requires --fanout-result")
            path, _, completion = persist_fanout_result(Path(args.fanout_request), Path(args.fanout_result))
        elif args.candidates:
            path, completion = run_batch(Path(args.candidates))
        else:
            row = _validated_rows([{"ticker": args.ticker, "cik": args.cik, "band": "unknown"}], bound=False)[0]
            path = _fresh(_data_path(reports_dir(), row, today()))
            upstream = stage_completion("single_deepdive_input", 1, reasons=["unbound_single_input"])
            init_error = None
            try:
                init_edgar()
            except Exception as exc:
                init_error = exc
            _, completion = _pull_and_save(row["ticker"], row["cik"], out=path,
                identity=_identity(row), binding=None, upstream=upstream, init_error=init_error)
        print(f"Deep-dive stage: {completion['status']}; artifact: {path}")
        return 0 if completion["status"] == "complete" else 2
    except (OSError, ValueError, TypeError) as exc:
        print(f"Deep-dive stage failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
