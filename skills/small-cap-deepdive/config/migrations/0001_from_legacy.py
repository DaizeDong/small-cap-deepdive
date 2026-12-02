"""Schema 0 -> 1: the flat root config.json becomes the grouped config/settings.json.

Each legacy key moves to its group. A value equal to the one the old scripts/config.example.json
template held was a copy of that template, not a choice, so it is dropped and the schema default
applies (the same value, except output_dir below). The old template's example SEC identity is
dropped too, because the loader never uses an example. output_dir defaulted to ./reports/smallcap
before this schema; a companion that never chose another root keeps reports/smallcap so its runs
land where they did. Keys this schema does not know are left out and reported by the dry run.
"""
import re

LEGACY = "config.json"
TARGET = "config/settings.json"

# legacy key -> (group, field, value in the old example template)
MOVES = {
    "sec_user_agent": ("sec", "user_agent", None),
    "market_cap_max": ("universe", "market_cap_max", 2000000000),
    "watch_band_max": ("universe", "watch_band_max", 5000000000),
    "micro_cap_max": ("universe", "micro_cap_max", 500000000),
    "min_dollar_vol": ("universe", "min_dollar_vol", 100000),
    "sic_hard_exclude": ("universe", "sic_review_prefixes",
                         ["2833", "2834", "2835", "2836", "38", "80", "737", "6", "5", "3944"]),
    "insider_source": ("sources", "insider", "openinsider"),
    "wacc": ("valuation", "wacc", 0.1),
    "equity_discount_rate": ("valuation", "equity_discount_rate", None),
    "cap_rate_low": ("valuation", "cap_rate_low", 0.09),
    "cap_rate_high": ("valuation", "cap_rate_high", 0.12),
    "normalize_years": ("valuation", "normalize_years", 5),
    "cyclical_cv_threshold": ("valuation", "cyclical_cv_threshold", 0.25),
    "python_cmd": ("runtime", "python_cmd", "python"),
}
OLD_OUTPUT_DEFAULT = "reports/smallcap"
EXAMPLE_IDENTITY = re.compile(r"@example\.(?:com|net|org)\b", re.IGNORECASE)


def _output_dir(value):
    if not isinstance(value, str) or not value.strip():
        return OLD_OUTPUT_DEFAULT
    value = value.strip().replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    return value


def migrate(tree, ctx):
    tree = dict(tree)
    legacy = tree.pop(LEGACY, None)
    if not isinstance(legacy, dict):
        return tree
    settings = dict(tree.get(TARGET) or {})
    for key, (group, field, template) in MOVES.items():
        if key not in legacy:
            continue
        value = legacy[key]
        if value == template and template is not None:
            continue
        if key == "sec_user_agent" and (not isinstance(value, str) or not value.strip()
                                        or EXAMPLE_IDENTITY.search(value)):
            continue
        if key == "equity_discount_rate" and value is None:
            continue
        settings.setdefault(group, {})[field] = value
    output = _output_dir(legacy.get("output_dir"))
    if output != "data/reports/smallcap":
        settings.setdefault("runtime", {})["output_dir"] = output
    elif "output_dir" in legacy:
        settings.setdefault("runtime", {})["output_dir"] = output
    tree[TARGET] = settings
    return tree
