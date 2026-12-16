"""STAGE 3 - CLEANING

1. Map country names from the 3 sources to one standard code (ISO3).
2. Remove regional totals and countries outside Africa and the Middle East.
3. Remove impossible values (limits are in config.yaml).
4. Fill short gaps only: a gap longer than 3 years stays empty.

Output: data/interim/*_clean.csv   Removed rows: data/rejected/
"""
from difflib import SequenceMatcher

import numpy as np
import pandas as pd

from ingestion import (FINAL, INTERIM, REJECTED, REPORTS, log, project_years, read_table,
                       read_un_names, read_worldbank_groups, save_changes, save_table)
from text_processing import normalize_name


# ---------- 1. country names ----------
def similarity(a, b):
    return SequenceMatcher(None, normalize_name(a), normalize_name(b)).ratio()


def build_country_mapping(cfg, wb, wiki, changes):
    """World Bank has ISO3 codes and the UN has M49 codes, so both match by code.
    Wikipedia has only names, so each country is searched in 3 steps:
    exact name -> name reviewed by hand (config.yaml) -> fuzzy match above the threshold."""
    countries = pd.DataFrame([(iso3, m49, region) for iso3, (m49, region) in cfg["countries"].items()],
                             columns=["iso3", "m49", "region"])
    countries["worldbank_name"] = countries["iso3"].map(
        wb.drop_duplicates("iso3").set_index("iso3")["worldbank_name"])
    countries["un_name"] = countries["m49"].map(read_un_names())

    by_name = {normalize_name(n): n for n in wiki["wikipedia_name"]}
    reviewed = cfg["cleaning"]["reviewed_names"]
    threshold = cfg["cleaning"]["fuzzy_threshold"]
    found, method, score = {}, {}, {}

    for c in countries.itertuples():
        for name in (c.un_name, c.worldbank_name):
            if pd.notna(name) and normalize_name(name) in by_name:
                found[c.iso3] = by_name[normalize_name(name)]
                method[c.iso3], score[c.iso3] = "exact name", 1.0
                break

    # every country without an exact match goes into a review table
    review = []
    left_names = [n for n in wiki["wikipedia_name"] if n not in found.values()]
    for c in countries[~countries["iso3"].isin(found)].itertuples():
        options = [(similarity(own, n), n) for n in left_names
                   for own in (c.un_name, c.worldbank_name) if pd.notna(own)]
        best_score, best = max(options) if options else (0.0, None)
        if reviewed.get(c.iso3) in left_names:
            found[c.iso3], method[c.iso3] = reviewed[c.iso3], "reviewed by hand"
            score[c.iso3] = max(similarity(own, reviewed[c.iso3])
                                for own in (c.un_name, c.worldbank_name) if pd.notna(own))
        elif best_score >= threshold:
            found[c.iso3], method[c.iso3], score[c.iso3] = best, "fuzzy match", best_score
        review.append({"iso3": c.iso3, "un_name": c.un_name, "worldbank_name": c.worldbank_name,
                       "best_fuzzy_candidate": best, "fuzzy_score": round(best_score, 2),
                       "threshold": threshold, "decision": method.get(c.iso3, "not found"),
                       "accepted_name": found.get(c.iso3)})
    save_table(pd.DataFrame(review), REPORTS / "fuzzy_match_review.csv")

    countries["wikipedia_name"] = countries["iso3"].map(found)
    countries["match_method"] = countries["iso3"].map(method).fillna("not found")
    countries["match_score"] = countries["iso3"].map(score).round(2)
    save_table(countries, FINAL / "country_code_mapping.csv")
    for how, part in countries.groupby("match_method"):
        c = part.iloc[0]
        changes.append(("map_names", "country", how, len(part),
                        f"{c.worldbank_name} / {c.un_name} / {c.wikipedia_name} -> {c.iso3}"))
    return countries


# ---------- 2. keep only the project countries ----------
def keep_scope(table, raw_rows, code, raw_code, allowed, reason, file, changes):
    """Filter the table, and save the raw rows behind what was removed."""
    removed = raw_rows[~raw_rows[raw_code].isin(allowed)].copy()
    removed["reject_reason"] = removed[raw_code].map(reason)
    save_table(removed, REJECTED / file)
    for text, count in removed["reject_reason"].value_counts().items():
        example = removed.loc[removed["reject_reason"] == text].iloc[0]
        changes.append(("remove_out_of_scope", raw_code, f"{file}: {text}", count,
                        f"{example[raw_code]} removed"))
    return table[table[code].isin(allowed)].copy()


# ---------- 3. impossible values ----------
def remove_out_of_range(table, limits, source, changes):
    removed = []
    for column, (low, high) in limits.items():
        if column not in table:
            continue
        bad = table[column].notna() & ~table[column].between(low, high)
        for row in table[bad].itertuples():
            removed.append({"source": source, "iso3": row.iso3, "year": row.year, "column": column,
                            "value": getattr(row, column),
                            "reject_reason": f"outside the allowed range {low} to {high}"})
        if bad.any():
            first = table[bad].iloc[0]
            changes.append(("range_check", column, f"outside {low} to {high} -> missing",
                            int(bad.sum()), f"{first['iso3']} {first['year']}: {first[column]} -> missing"))
        table.loc[bad, column] = np.nan
    return table, removed


# ---------- 4. missing values ----------
def fill_short_gaps(values, max_gap):
    """Straight line between the two known years around a gap, only if the gap is short.
    pandas interpolate(limit=3) is not enough: in a 6-year gap it would still fill 3 years.
    Empty years at the start or the end are never filled, because one side is unknown."""
    values = values.copy()
    known = np.flatnonzero(values.notna().to_numpy())
    for left, right in zip(known[:-1], known[1:]):
        gap = right - left - 1
        if 0 < gap <= max_gap:
            step = (values.iloc[right] - values.iloc[left]) / (gap + 1)
            for k in range(1, gap + 1):
                values.iloc[left + k] = values.iloc[left] + step * k
    return values


def fill_table(table, columns, max_gap, source, changes):
    table = table.sort_values(["iso3", "year"]).reset_index(drop=True)
    filled_cells = []
    for column in columns:
        new = table.groupby("iso3")[column].transform(fill_short_gaps, max_gap=max_gap)
        filled = table[column].isna() & new.notna()
        for row, value in zip(table[filled].itertuples(), new[filled]):
            filled_cells.append({"source": source, "iso3": row.iso3, "year": row.year,
                                 "column": column, "filled_value": value})
        if filled.any():
            i = filled.idxmax()
            changes.append(("fill_gaps", column, f"line between known years, gap <= {max_gap}",
                            int(filled.sum()),
                            f"{table['iso3'][i]} {table['year'][i]}: missing -> {new[i]:.2f}"))
        table[column] = new
    return table, filled_cells


def on_full_grid(table, codes, years):
    """One row for every country and year, so that missing years are visible as gaps."""
    grid = pd.MultiIndex.from_product([codes, years], names=["iso3", "year"]).to_frame(index=False)
    return grid.merge(table, on=["iso3", "year"], how="left", validate="one_to_one")


def run(cfg):
    changes = []
    settings = cfg["cleaning"]
    wb = read_table(INTERIM / "worldbank_table.csv")
    un = read_table(INTERIM / "un_table.csv")
    wiki = read_table(INTERIM / "wikipedia_table.csv")
    wb_columns = list(cfg["worldbank"]["indicators"].values())
    un_columns = list(cfg["un_sdg"]["series"].values())

    mapping = build_country_mapping(cfg, wb, wiki, changes)
    codes = mapping["iso3"].tolist()

    groups = read_worldbank_groups()
    wb = keep_scope(wb, read_table(INTERIM / "worldbank_selected_rows.csv"), "iso3", "Country Code",
                    codes, lambda c: "regional or income group, not a country" if c in groups
                    else "country outside Africa and the Middle East",
                    "worldbank_out_of_scope.csv", changes)
    un = keep_scope(un, read_table(INTERIM / "un_selected_rows.csv"), "m49", "geoAreaCode",
                    mapping["m49"].tolist(), lambda c: "region or country outside the project list",
                    "un_out_of_scope.csv", changes)
    un["iso3"] = un["m49"].map(mapping.set_index("m49")["iso3"])
    wiki = keep_scope(wiki, wiki, "wikipedia_name", "wikipedia_name",
                      mapping["wikipedia_name"].dropna().tolist(),
                      lambda c: "country outside the project list",
                      "wikipedia_out_of_scope.csv", changes)
    wiki["iso3"] = wiki["wikipedia_name"].map(
        mapping.dropna(subset=["wikipedia_name"]).set_index("wikipedia_name")["iso3"])
    save_table(wiki, INTERIM / "wikipedia_scoped.csv")

    years = project_years(cfg)
    wb = on_full_grid(wb[["iso3", "year"] + wb_columns], codes, years)
    un = on_full_grid(un[["iso3", "year"] + un_columns], codes, years)
    save_table(wb.merge(un, on=["iso3", "year"], validate="one_to_one"),
               INTERIM / "before_cleaning.csv")             # kept for the before/after figures

    removed, filled = [], []
    for source, table, columns in (("worldbank", wb, wb_columns), ("un", un, un_columns)):
        table, bad = remove_out_of_range(table, settings["valid_range"], source, changes)
        table, new = fill_table(table, columns, settings["max_gap_years"], source, changes)
        removed += bad
        filled += new
        save_table(table, INTERIM / f"{source}_clean.csv")
    save_table(pd.DataFrame(removed, columns=["source", "iso3", "year", "column", "value",
                                              "reject_reason"]), REJECTED / "out_of_range_values.csv")
    save_table(pd.DataFrame(filled, columns=["source", "iso3", "year", "column", "filled_value"]),
               INTERIM / "filled_values.csv")
    save_changes("cleaning", changes)
    log.info("cleaning finished: %d values removed, %d filled", len(removed), len(filled))
