"""STAGE 5 - INTEGRATION

Main merge:   World Bank + UN, by country code and year  (one row to one row)
Second merge: + Wikipedia HDI, by country code           (many years to one country)

Output: data/interim/merged.csv, reports/integration_report.md,
        data/final/missing_coverage_report.csv
"""
import pandas as pd

from ingestion import (FINAL, INTERIM, REJECTED, REPORTS, log, project_years, read_table,
                       save_changes, save_table, to_markdown)


def longest_gap(is_missing):
    longest = run = 0
    for missing in is_missing:
        run = run + 1 if missing else 0
        longest = max(longest, run)
    return longest


def coverage_report(cfg, mapping, wiki):
    """For every country and indicator: how many years have a source value (nothing filled)."""
    before = read_table(INTERIM / "before_cleaning.csv")
    sources = {c: "World Bank" for c in cfg["worldbank"]["indicators"].values()}
    sources |= {c: "UN" for c in cfg["un_sdg"]["series"].values()}
    rows = []
    for iso3, part in before.groupby("iso3"):
        for column, source in sources.items():
            missing = part[column].isna()
            rows.append({"iso3": iso3, "source": source, "indicator": column,
                         "years_with_data": int((~missing).sum()),
                         "years_missing": int(missing.sum()),
                         "longest_gap_years": longest_gap(missing)})
    for iso3 in mapping["iso3"]:
        has = iso3 in set(wiki["iso3"])
        rows.append({"iso3": iso3, "source": "Wikipedia", "indicator": "hdi (one year only)",
                     "years_with_data": int(has), "years_missing": int(not has),
                     "longest_gap_years": int(not has)})
    report = pd.DataFrame(rows)
    report.insert(1, "country", report["iso3"].map(mapping.set_index("iso3")["country"]))
    report["no_data_at_all"] = report["years_with_data"] == 0
    save_table(report, FINAL / "missing_coverage_report.csv")
    return report


def run(cfg):
    mapping = read_table(FINAL / "country_code_mapping.csv")
    # short everyday names for the final table: Wikipedia's, or the UN's when there is none
    mapping["country"] = mapping["wikipedia_name"].fillna(mapping["un_name"])
    wiki = read_table(INTERIM / "wikipedia_clean.csv")
    columns = {"worldbank": list(cfg["worldbank"]["indicators"].values()),
               "un": list(cfg["un_sdg"]["series"].values())}

    # rows where a source has no value at all must not count as a match
    tables, empty = {}, {}
    for source in ("worldbank", "un"):
        table = read_table(INTERIM / f"{source}_clean.csv")
        tables[source] = table.dropna(subset=columns[source], how="all")
        empty[source] = len(table) - len(tables[source])

    # ---- main merge: validate stops the pipeline if a key is repeated ----
    merged = tables["worldbank"].merge(tables["un"], on=["iso3", "year"], how="outer",
                                       validate="one_to_one", indicator=True)
    matched = merged["_merge"].value_counts()
    counts = pd.DataFrame({"rows_found_in": ["both sources", "World Bank only", "UN only"],
                           "rows": [int(matched.get(k, 0)) for k in ("both", "left_only", "right_only")]})
    save_table(counts, INTERIM / "merge_counts.csv")
    merged = merged.drop(columns="_merge")
    rows_main = len(merged)

    # ---- second merge: HDI is published for one year, so it describes the country ----
    hdi = wiki[["iso3", "hdi", "hdi_rank", "hdi_rank_change", "hdi_growth_pct", "hdi_group"]]
    hdi = hdi.rename(columns={c: f"{c}_{cfg['wikipedia']['hdi_year']}" for c in ("hdi", "hdi_rank")})
    merged = merged.merge(hdi, on="iso3", how="left", validate="many_to_one", indicator=True)
    with_hdi = int((merged["_merge"] == "both").sum())
    merged = merged.drop(columns="_merge")

    merged = mapping[["iso3", "country", "region"]].merge(merged, on="iso3", how="right",
                                                          validate="one_to_many")
    filled = read_table(INTERIM / "filled_values.csv").groupby(["iso3", "year"]).size()
    merged["filled_values"] = [int(filled.get((r.iso3, r.year), 0)) for r in merged.itertuples()]
    merged = merged.sort_values(["iso3", "year"])
    save_table(merged, INTERIM / "merged.csv")

    # country-years with no value in either source are not published, but they are recorded
    grid = read_table(INTERIM / "before_cleaning.csv")[["iso3", "year"]]
    kept = set(zip(merged["iso3"], merged["year"]))
    nothing = grid[[key not in kept for key in zip(grid["iso3"], grid["year"])]]
    save_table(nothing.assign(reject_reason="no value in any World Bank or UN indicator"),
               REJECTED / "empty_country_years.csv")

    report = coverage_report(cfg, mapping, wiki)
    by_source = report.groupby(["source", "country"])["years_with_data"].sum()
    absent = [{"source": s, "countries with no data": ", ".join(part[part == 0].index.get_level_values(1)) or "none"}
              for s, part in by_source.groupby(level=0)]
    by_indicator = (report[report["no_data_at_all"]].groupby(["source", "indicator"])["country"]
                    .agg(["size", ", ".join]).reset_index())
    by_indicator.columns = ["source", "indicator", "countries", "names"]

    text = f"""# Integration report

Written by `src/integration.py`. Project countries: {len(mapping)}. Years: {len(project_years(cfg))}.

## Merge 1 (main): World Bank + UN
- Key: `iso3` + `year`. Cardinality: one to one (checked by `validate="one_to_one"`).
- Rows before: World Bank {len(tables['worldbank'])}, UN {len(tables['un'])}.
  Country-years where that source had no value at all were left out first
  (World Bank {empty['worldbank']}, UN {empty['un']}).
- Type: outer join, so a row found in only one source is kept.

{to_markdown(counts)}

- Rows after: {rows_main}

## Merge 2: + Wikipedia HDI
- Key: `iso3`. Cardinality: many to one (checked by `validate="many_to_one"`).
- Why not by year: the page gives HDI for {cfg['wikipedia']['hdi_year']} only. Joining by year would
  leave HDI empty in all the other years, so it is a fact about the country and the
  year is written in the column name.
- Rows before: {rows_main}. Rows after: {len(merged)}. Rows that received an HDI value: {with_hdi}.

## Countries missing from a whole source
{to_markdown(pd.DataFrame(absent))}

## Countries with no data for one indicator
{to_markdown(by_indicator)}

Details for every country and indicator: `data/final/missing_coverage_report.csv`
"""
    (REPORTS / "integration_report.md").write_text(text, encoding="utf-8")
    save_changes("integration", [
        ("merge", "iso3 + year", "outer join World Bank + UN", rows_main,
         f"{len(tables['worldbank'])} + {len(tables['un'])} rows -> {rows_main}"),
        ("drop_empty", "all", "country-year with no value in any indicator", len(nothing),
         "see data/rejected/empty_country_years.csv")])
    log.info("integration finished: %d rows", len(merged))
