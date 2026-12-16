"""STAGE 4 - TEXT PROCESSING

Uses patterns (regex) to turn the scraped Wikipedia text into clean values:
    'Increase (3)'  -> 3        'Decrease 0.11%' -> -0.11
    'Steady'        -> 0        'Somalia[a]'     -> 'Somalia'

normalize_name() is also used by the cleaning stage to compare country names.
"""
import re
import unicodedata

import pandas as pd

from ingestion import INTERIM, log, read_table, save_changes, save_table


def strip_footnotes(text):
    """Remove markers such as [a], [12], [note 3] and extra or invisible spaces."""
    text = re.sub(r"\[[^\]]*\]", "", str(text))
    return re.sub(r"\s+", " ", text.replace("​", "")).strip()


def parse_rank_change(text):
    """'Increase (3)' -> 3, 'Decrease (2)' -> -2, 'Steady' -> 0, anything else -> None"""
    text = strip_footnotes(text)
    if text.startswith("Steady"):
        return 0
    match = re.fullmatch(r"(Increase|Decrease)\s*\(?(\d+)\)?", text)
    if not match:
        return None
    return int(match.group(2)) * (1 if match.group(1) == "Increase" else -1)


def parse_growth(text):
    """'Increase 0.28%' -> 0.28, 'Decrease 0.11%' -> -0.11, a dash -> None
    The page writes a fall as a down arrow with a positive number, so the sign is in the arrow."""
    text = strip_footnotes(text).replace("−", "-")
    match = re.fullmatch(r"(Increase|Decrease|Steady)?\s*([+-]?\d+(?:\.\d+)?)\s*%", text)
    if not match:
        return None
    number = float(match.group(2))
    return -abs(number) if match.group(1) == "Decrease" else number


def normalize_name(name):
    """Make names comparable: 'The Gambia' and 'Gambia, The' -> 'gambia'"""
    text = strip_footnotes(name)
    text = unicodedata.normalize("NFKD", text)                       # e with accent -> e + accent
    text = "".join(c for c in text if not unicodedata.combining(c))  # drop the accent
    text = re.sub(r"[^a-z ]", " ", text.lower())
    return " ".join(word for word in text.split() if word != "the")


TESTS = [
    (strip_footnotes, "Somalia[a]", "Somalia"),
    (strip_footnotes, " South  Sudan [note 2]", "South Sudan"),
    (parse_rank_change, "Increase (3)", 3),
    (parse_rank_change, "Decrease (12)", -12),
    (parse_rank_change, "Steady", 0),
    (parse_rank_change, "—", None),
    (parse_growth, "Increase 0.28%", 0.28),
    (parse_growth, "Decrease 0.11%", -0.11),
    (parse_growth, "—", None),
    (normalize_name, "Gambia, The", "gambia"),
    (normalize_name, "The Gambia", "gambia"),
    (normalize_name, "São Tomé and Príncipe", "sao tome and principe"),
]


def run_tests():
    """Small tests for every pattern. The pipeline stops if one fails."""
    for function, given, expected in TESTS:
        got = function(given)
        if got != expected:
            raise AssertionError(f"{function.__name__}({given!r}) gave {got!r}, not {expected!r}")
    log.info("text rules: %d of %d tests passed", len(TESTS), len(TESTS))


def run(cfg):
    run_tests()
    raw = read_table(INTERIM / "wikipedia_scoped.csv")
    clean = pd.DataFrame({
        "iso3": raw["iso3"],
        "wikipedia_name": raw["wikipedia_name"].map(strip_footnotes),
        "hdi_rank": pd.to_numeric(raw["rank"].map(strip_footnotes), errors="coerce").astype("Int64"),
        "hdi_rank_change": raw["rank_change"].map(parse_rank_change).astype("Int64"),
        "hdi": pd.to_numeric(raw["hdi"].map(strip_footnotes), errors="coerce"),
        "hdi_growth_pct": raw["hdi_growth"].map(parse_growth).astype(float),
        "hdi_group": raw["hdi_group"].str.replace(" human development", "", regex=False),
        "raw_row": raw["raw_row"]})
    save_table(clean, INTERIM / "wikipedia_clean.csv")

    changes = []
    for new, old, rule in (("hdi_rank_change", "rank_change", "arrow word + number -> signed number"),
                           ("hdi_growth_pct", "hdi_growth", "arrow gives the sign, % removed")):
        falls = raw.index[raw[old].str.startswith("Decrease", na=False)]
        i = falls[0] if len(falls) else 0
        changes.append((new, new, rule, len(clean), f"{raw[old][i]} -> {clean[new][i]}"))
        for j in clean.index[clean[new].isna()]:
            changes.append((new, new, "no number on the page, left missing", 1,
                            f"{raw['wikipedia_name'][j]}: {raw[old][j]}"))
    save_changes("text", changes)
    log.info("text processing finished")
