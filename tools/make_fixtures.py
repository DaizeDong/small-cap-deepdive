"""Generate the synthetic example files this repository ships.

Run `python tools/make_fixtures.py` from the repository root to rewrite them in place, or pass
`--out DIR` to write them flat into DIR (data_boundary compares that output byte for byte).
Every value is invented; no row is a real observation.
"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_EXAMPLE = "skills/small-cap-deepdive/scripts/config.example.json"


def _quote(symbol, price, day):
    return {"schema_version": 1, "available": True, "price": price, "ticker": symbol,
            "requested_date": day, "resolved_date": day, "source": "yfinance",
            "price_basis": "yfinance_auto_adjust", "price_column": "Close", "reason": None}


def _verdict(ticker, rating, probability):
    day = "2000-01-01"
    return {"verdict_date": day, "ticker": ticker, "benchmark": "SYNBENCH", "rating": rating,
            "horizon_months": 1, "entry_date": day, "entry_price": 10.0,
            "benchmark_entry_price": 20.0, "entry_quote": _quote(ticker, 10.0, day),
            "benchmark_entry_quote": _quote("SYNBENCH", 20.0, day), "implied_prob": probability,
            "scored": False, "adjudication": None, "stock_return_pct": None,
            "realized_excess_pct": None, "brier": None, "confidence": 0.8,
            "theme": "synthetic-theme", "synthetic_fixture": True,
            "thesis": "Generated fictional observation; not a position or provider result.",
            "stock_return_pct_unrounded": None, "realized_excess_pct_unrounded": None}


def examples():
    config = {
        "schema_version": 1,
        "sec_user_agent": "small-cap-deepdive example user1@example.com",
        "output_dir": "./reports/smallcap",
        "market_cap_max": 2_000_000_000,
        "watch_band_max": 5_000_000_000,
        "micro_cap_max": 500_000_000,
        "min_dollar_vol": 100_000,
        "sic_hard_exclude": ["2833", "2834", "2835", "2836", "38", "80", "737", "6", "5", "3944"],
        "python_cmd": "python",
        "insider_source": "openinsider",
        "wacc": 0.10,
        "cap_rate_low": 0.09,
        "cap_rate_high": 0.12,
        "normalize_years": 5,
        "cyclical_cv_threshold": 0.25,
    }
    rows = [_verdict("SYNEXAMPLEA", "买入", 0.8),
            _verdict("SYNEXAMPLEB", "观察", 0.5),
            _verdict("SYNEXAMPLEC", "避开", 0.2)]
    scorecard = [
        "# Track-Forward Calibration Scorecard",
        "",
        "> Generated synthetic shape example. No row is a real observation.",
        "> Real scorecards are written only in the configured PRIVATE companion.",
        "",
        "## Status: 0 Scored / 3 Pending",
        "",
        "**Calibration unknown until verdicts mature.**",
        "",
        "The generated rows contain no adjudication receipts or realized returns.",
        "BUY review coverage is 0/1; price quarantine is 0. No Brier score, hit rate,",
        "or predictive-edge claim is available.",
        "",
        "## Pending Verdicts",
        "",
        "| Ticker | Theme | Rating | p_implied | Verdict Date | Maturity Date |",
        "|---|---|---|---|---|---|",
    ]
    for row in rows:
        scorecard.append(f"| {row['ticker']} | {row['theme']} | {row['rating']} | "
                         f"{row['implied_prob']:.2f} | 2000-01-01 | 2000-01-31 |")
    return {
        CONFIG_EXAMPLE: (json.dumps(config, indent=2) + "\n").encode("utf-8"),
        "metrics/verdicts.jsonl.example": "".join(
            json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in rows).encode("utf-8"),
        "metrics/scorecard.md.example": ("\n".join(scorecard) + "\n").encode("utf-8"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail if a shipped example differs")
    parser.add_argument("--out", type=Path, help="write the examples flat into this directory")
    args = parser.parse_args()
    for name, content in examples().items():
        path = ROOT / name if args.out is None else args.out / Path(name).name
        if args.check:
            if not path.is_file() or path.read_bytes() != content:
                raise SystemExit("generated fixture mismatch: " + str(path))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    print("synthetic fixtures match" if args.check else "synthetic fixtures generated")


if __name__ == "__main__":
    main()
