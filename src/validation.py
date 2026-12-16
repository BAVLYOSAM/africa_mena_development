"""STAGE 7 - VALIDATION

Checks that the merged dataset is correct and logical. Every check gives a list of failing rows;
an empty list means it passed. The pipeline does not publish when a check fails.

Output: reports/validation_report.md, reports/row_counts.csv
"""
import pandas as pd

from ingestion import (FINAL, INTERIM, REJECTED, REPORTS, log, project_years, read_manifest,
                       read_table, save_table, to_markdown, verify_manifest)


def row_reconciliation():
    """Raw rows must equal kept rows + rejected rows, for every source."""
    entries = pd.DataFrame(read_manifest())
    entries["rows"] = entries["rows"].astype(int)

    def raw(prefix):
        return int(entries.loc[entries["file"].str.startswith(prefix), "rows"].sum())

    def rejected(*files):
        return sum(len(read_table(REJECTED / f)) for f in files)

    wb_out = "worldbank_out_of_scope.csv"
    un_out = "un_out_of_scope.csv"
    rows = [
        ("World Bank", raw("worldbank/"), rejected("worldbank_unused_indicators.csv.gz", wb_out),
         len(read_table(INTERIM / "worldbank_selected_rows.csv")) - rejected(wb_out)),
        ("UN SDG API", raw("un_sdg/") - raw("un_sdg/geoareas_"),
         rejected("un_split_or_invalid_rows.csv", un_out),
         len(read_table(INTERIM / "un_selected_rows.csv")) - rejected(un_out)),
        ("Wikipedia", raw("wikipedia/"),
         rejected("wikipedia_not_country_rows.csv", "wikipedia_out_of_scope.csv"),
         len(read_table(INTERIM / "wikipedia_clean.csv")))]
    table = pd.DataFrame(rows, columns=["source", "raw_rows", "rejected_rows", "kept_rows"])
    table["reconciles"] = table["raw_rows"] == table["rejected_rows"] + table["kept_rows"]
    save_table(table, REPORTS / "row_counts.csv")
    return table


def filled_gap_lengths(filled):
    """Length of every run of filled years, to prove that no long gap was filled."""
    filled = filled.sort_values(["source", "iso3", "column", "year"])
    new_run = filled.groupby(["source", "iso3", "column"])["year"].diff() != 1
    return filled.groupby(new_run.cumsum()).size()


def run_checks(cfg, data):
    limits = cfg["cleaning"]["valid_range"]
    years = project_years(cfg)
    grid = read_table(INTERIM / "before_cleaning.csv")
    filled = read_table(INTERIM / "filled_values.csv")
    counts = row_reconciliation()
    hdi = f"hdi_{cfg['wikipedia']['hdi_year']}"
    rank = f"hdi_rank_{cfg['wikipedia']['hdi_year']}"
    checks = []          # (name, number of failing rows)

    def outside(columns):
        return sum(int((data[c].notna() & ~data[c].between(*limits[c])).sum()) for c in columns)

    percent = [c for c in limits if c.endswith("_pct") or "_pct_" in c]
    checks.append(("country + year is unique", int(data.duplicated(["iso3", "year"]).sum())))
    checks.append(("no missing country code, name, region or year",
                   int(data[["iso3", "country", "region", "year"]].isna().any(axis=1).sum())))
    checks.append((f"all {len(cfg['countries'])} project countries are present, and no other",
                   len(set(cfg["countries"]) ^ set(data["iso3"]))))
    checks.append((f"years are between {years[0]} and {years[-1]}",
                   int((~data["year"].between(years[0], years[-1])).sum())))
    times = pd.Series([m["retrieved_at_utc"] for m in read_manifest()])
    bad_times = pd.to_datetime(times, format="%Y-%m-%dT%H:%M:%SZ", errors="coerce", utc=True).isna()
    checks.append(("no invalid dates: every source year, and every download time (UTC)",
                   len(read_table(REJECTED / "invalid_dates.csv")) + int(bad_times.sum())))
    checks.append(("percentages are between 0 and 100", outside(percent)))
    low, high = limits["life_expectancy"]
    checks.append((f"life expectancy is between {low} and {high} years", outside(["life_expectancy"])))
    checks.append(("other numbers are inside the limits in config.yaml",
                   outside([c for c in limits if c not in percent + ["life_expectancy"]])))
    checks.append(("HDI is between 0 and 1", int((data[hdi].notna() & ~data[hdi].between(0, 1)).sum())))
    ranked = data.drop_duplicates("iso3").dropna(subset=[rank]).sort_values(rank)
    checks.append(("a better HDI rank never has a lower HDI", int((ranked[hdi].diff() > 0).sum())))
    max_gap = cfg["cleaning"]["max_gap_years"]
    checks.append((f"no filled gap is longer than {max_gap} years",
                   int((filled_gap_lengths(filled) > max_gap).sum())))
    checks.append(("published rows + empty rows = countries x years",
                   abs(len(grid) - len(data) - len(read_table(REJECTED / "empty_country_years.csv")))))
    checks.append(("raw rows = kept + rejected, in every source", int((~counts["reconciles"]).sum())))
    both = data.dropna(subset=["internet_users_pct", "internet_users_pct_un"])
    share = ((both["internet_users_pct"] - both["internet_users_pct_un"]).abs() > 5).mean()
    checks.append(("World Bank and UN internet values agree (under 5% of rows differ by more than 5 points)",
                   0 if share < 0.05 else int(share * len(both))))
    checks.append(("raw files match the manifest hashes", 0 if verify_manifest() else 1))
    return pd.DataFrame(checks, columns=["check", "failing_rows"]), counts


def run(cfg):
    data = read_table(INTERIM / "merged.csv")
    checks, counts = run_checks(cfg, data)
    checks.insert(1, "passed", checks["failing_rows"] == 0)
    number = data.select_dtypes("number").drop(columns="year")
    summary = number.describe().T[["count", "min", "50%", "max"]].round(2).rename_axis("column").reset_index()
    text = f"""# Validation report

Written by `src/validation.py`. Passed: {int(checks['passed'].sum())} of {len(checks)} checks.

{to_markdown(checks)}

## Row counts
{to_markdown(counts)}

One World Bank raw row is one country + indicator with all its years. One UN raw row is one value.

## Summary of the final numbers
{to_markdown(summary)}
"""
    (REPORTS / "validation_report.md").write_text(text, encoding="utf-8")
    for c in checks[~checks["passed"]].itertuples():
        log.error("FAILED: %s (%d rows)", c.check, c.failing_rows)
    log.info("validation: %d of %d checks passed", checks["passed"].sum(), len(checks))
    if not checks["passed"].all():
        raise ValueError("validation failed, nothing was published: see reports/validation_report.md")


def trace(cfg, iso3, year):
    """Show where one final row came from: raw rows, removed values and filled values."""
    def show(title, table):
        print(f"\n--- {title}")
        print(table.to_string(index=False) if len(table) else "(nothing)")

    final = read_table(FINAL / "country_development_profiles.csv")
    row = final[(final["iso3"] == iso3) & (final["year"] == year)]
    print(f"--- final row {iso3} {year}")
    print(row.T.to_string(header=False) if len(row) else "(not published)")
    wb = read_table(INTERIM / "worldbank_selected_rows.csv")
    show("World Bank raw rows", wb.loc[wb["Country Code"] == iso3,
                                       ["raw_row", "Indicator Code", str(year)]])
    un = read_table(INTERIM / "un_selected_rows.csv")
    show("UN raw rows", un[(un["geoAreaCode"] == cfg["countries"][iso3][0])
                           & (un["timePeriodStart"] == year)])
    wiki = read_table(INTERIM / "wikipedia_scoped.csv")
    show("Wikipedia raw row", wiki[wiki["iso3"] == iso3])
    for title, path in (("removed values", REJECTED / "out_of_range_values.csv"),
                        ("filled values", INTERIM / "filled_values.csv")):
        table = read_table(path)
        show(title, table[(table["iso3"] == iso3) & (table["year"] == year)])
