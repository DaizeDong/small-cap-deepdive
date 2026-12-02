"""Generate the synthetic example files this repository ships.

Run `python tools/make_fixtures.py` from the repository root to rewrite them in place, or pass
`--out DIR` to write them flat into DIR (data_boundary compares that output byte for byte).
Every value is invented; no row is a real observation.
"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_EXAMPLE = "settings.json.example"


def _build(schema, node):
    """A synthetic settings document: each field's first synthetic example, else its default."""
    while isinstance(node, dict) and "$ref" in node:
        target = schema
        for part in node["$ref"][2:].split("/"):
            target = target[part]
        node = dict(target, **{k: v for k, v in node.items() if k != "$ref"})
    if node.get("examples"):
        return node["examples"][0]
    if "default" in node:
        return node["default"]
    if node.get("type") == "object" and "properties" in node:
        return {k: _build(schema, sub) for k, sub in node["properties"].items()}
    raise ValueError("a field without example or default cannot be shown")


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
    schema = json.loads((ROOT / "config.schema.json").read_text(encoding="utf-8"))
    config = _build(schema, schema["properties"]["settings"])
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
