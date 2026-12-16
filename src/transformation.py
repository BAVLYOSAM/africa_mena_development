"""STAGE 2 - TRANSFORMATION (structuring the raw data)

Turns the 3 raw sources into 3 tidy tables:
    World Bank: melt (year columns -> rows), then pivot (indicators -> columns)
    UN:         keep only the national totals, then pivot
    Wikipedia:  HTML table -> normal table (merged cells opened, arrow images -> words)

Output: data/interim/*_table.csv   Rejected rows: data/rejected/
"""
import pandas as pd

from ingestion import (INTERIM, REJECTED, log, project_years, read_un, read_wikipedia,
                       read_worldbank, save_changes, save_table)


def parse_year(values):
    """Year -> date in UTC with one explicit format. Anything invalid becomes NaT.
    The UN API sends years as 2008.0, so a final '.0' is removed first."""
    text = values.astype(str).str.replace(r"\.0$", "", regex=True)
    return pd.to_datetime(text, format="%Y", errors="coerce", utc=True)


def find_invalid_dates(source, values, changes):
    """List the year values that parse_year cannot read, log them and count them."""
    bad = values[parse_year(values).isna()]
    changes.append(("parse_year", f"year ({source})", "format %Y -> UTC date, invalid -> rejected",
                    len(bad), f"{values.iloc[0]} -> {parse_year(values.head(1)).iloc[0]}"))
    if len(bad):
        log.warning("%s: %d invalid dates, see data/rejected/invalid_dates.csv", source, len(bad))
    return pd.DataFrame({"source": source, "raw_value": bad, "reject_reason": "not a valid year"})


# ---------- World Bank ----------
def transform_worldbank(cfg, changes):
    names = cfg["worldbank"]["indicators"]
    raw = read_worldbank(cfg)

    selected = raw[raw["Indicator Code"].isin(list(names))]
    not_selected = raw[~raw["Indicator Code"].isin(list(names))]
    # hundreds of thousands of rows, so only their keys are saved, compressed
    save_table(not_selected[["raw_row", "Country Code", "Indicator Code"]]
               .assign(reject_reason="indicator not used in this project"),
               REJECTED / "worldbank_unused_indicators.csv.gz")
    changes.append(("select_indicators", "Indicator Code", f"keep {len(names)} indicators",
                    len(not_selected), f"{len(raw)} rows -> {len(selected)} rows"))
    found = selected["Indicator Code"].nunique()
    if found != len(names):
        raise ValueError(f"only {found} of {len(names)} World Bank indicators were found")
    save_table(selected, INTERIM / "worldbank_selected_rows.csv")

    # Reshape 1: one column per year -> one row per year
    years = [str(y) for y in project_years(cfg)]
    long = selected.melt(id_vars=["Country Name", "Country Code", "Indicator Code"],
                         value_vars=years, var_name="year", value_name="value")
    changes.append(("melt_years", "year", "year columns become rows", len(long),
                    f"{selected.shape[0]} rows x {len(years)} year columns -> {len(long)} rows"))

    # Reshape 2: one row per indicator -> one column per indicator
    invalid_dates = find_invalid_dates("World Bank", long["year"], changes)
    long["year"] = parse_year(long["year"]).dt.year
    long = long.dropna(subset=["year"]).astype({"year": int})
    wide = (long.pivot(index=["Country Code", "Country Name", "year"],
                       columns="Indicator Code", values="value")
            .rename(columns=names).reset_index()
            .rename(columns={"Country Code": "iso3", "Country Name": "worldbank_name"}))
    changes.append(("pivot_indicators", "Indicator Code", "indicators become columns", len(wide),
                    f"{len(long)} rows -> {wide.shape[0]} rows x {wide.shape[1]} columns"))
    save_table(wide, INTERIM / "worldbank_table.csv")
    return invalid_dates


# ---------- UN ----------
def transform_un(cfg, changes):
    names = cfg["un_sdg"]["series"]
    raw = read_un(cfg)
    raw["geoAreaCode"] = pd.to_numeric(raw["geoAreaCode"], errors="coerce")
    raw["number"] = pd.to_numeric(raw["value"], errors="coerce")
    raw["date"] = parse_year(raw["timePeriodStart"])
    invalid_dates = find_invalid_dates("UN", raw["timePeriodStart"], changes)

    # One reason per rejected row. The first rule that applies wins.
    reason = pd.Series(pd.NA, index=raw.index, dtype="object")
    for dimension, total in cfg["un_sdg"]["totals"].items():
        column = "dimensions." + dimension
        if column in raw:
            is_split = raw[column].notna() & ~raw[column].isin(total)
            reason[is_split & reason.isna()] = f"split by {dimension.lower()}, not the national total"
    reason[raw["number"].isna() & reason.isna()] = "value is not a number"
    reason[raw["date"].isna() & reason.isna()] = "invalid year"
    kept = raw[reason.isna()]
    repeated = kept.duplicated(["series", "geoAreaCode", "timePeriodStart"])
    reason[kept.index[repeated]] = "duplicate series + area + year (first one kept)"

    columns = ["raw_file", "raw_row", "series", "geoAreaCode", "geoAreaName",
               "timePeriodStart", "value"]
    rejected = raw.loc[reason.notna(), columns].assign(reject_reason=reason.dropna())
    save_table(rejected, REJECTED / "un_split_or_invalid_rows.csv")
    for text, count in rejected["reject_reason"].value_counts().items():
        changes.append(("select_totals", "dimensions", text, count, "see data/rejected/"))

    selected = raw[reason.isna()]
    save_table(selected[columns], INTERIM / "un_selected_rows.csv")
    wide = (selected.assign(year=selected["date"].dt.year)
            .pivot(index=["geoAreaCode", "year"], columns="series", values="number")
            .rename(columns=names).reset_index()
            .rename(columns={"geoAreaCode": "m49"}))
    missing = [c for c in names.values() if c not in wide]
    if missing:
        raise ValueError(f"no national totals found for: {missing}")
    changes.append(("pivot_series", "series", "series become columns", len(wide),
                    f"{len(selected)} rows -> {wide.shape[0]} rows x {wide.shape[1]} columns"))
    save_table(wide, INTERIM / "un_table.csv")
    return invalid_dates


# ---------- Wikipedia ----------
def cell_text(cell):
    """Text of a cell, with an arrow image written as a word: [up arrow] (3) -> 'Increase (3)'"""
    words = [img["alt"] for img in cell.find_all("img") if img.get("alt") in
             ("Increase", "Decrease", "Steady")]
    return " ".join(words + [cell.get_text(" ", strip=True)]).strip()


def transform_wikipedia(changes):
    columns = ["rank", "rank_change", "wikipedia_name", "hdi", "hdi_growth"]
    rows, rejected = [], []
    section = None
    open_cells = {}            # column number -> (text, how many more rows it covers)
    for number, tr in enumerate(read_wikipedia().find_all("tr"), start=1):
        cells = tr.find_all(["th", "td"])
        if number == 1 or len(cells) == 1:
            text = tr.get_text(" ", strip=True)
            rejected.append({"raw_row": number, "text": text, "reject_reason":
                             "header row" if number == 1 else "section title, not a country"})
            if number > 1:
                section = text
            continue
        values, cells = [], iter(cells)
        for c in range(len(columns)):
            if open_cells.get(c, ("", 0))[1] > 0:       # covered by a merged cell from above
                text, left = open_cells[c]
                open_cells[c] = (text, left - 1)
            else:
                cell = next(cells)
                text = cell_text(cell)
                open_cells[c] = (text, int(cell.get("rowspan", 1)) - 1)
            values.append(text)
        rows.append({"raw_row": number, "hdi_group": section, **dict(zip(columns, values))})
    save_table(pd.DataFrame(rejected), REJECTED / "wikipedia_not_country_rows.csv")
    save_table(pd.DataFrame(rows), INTERIM / "wikipedia_table.csv")
    changes.append(("html_to_table", "all", "remove header and section title rows",
                    len(rejected), rejected[-1]["text"]))
    changes.append(("html_to_table", "rank_change", "arrow image replaced by its label",
                    len(rows), f"[arrow image] -> {rows[0]['rank_change']}"))


def run(cfg):
    changes = []
    invalid_dates = [transform_worldbank(cfg, changes), transform_un(cfg, changes)]
    save_table(pd.concat(invalid_dates), REJECTED / "invalid_dates.csv")
    transform_wikipedia(changes)
    save_changes("transformation", changes)
    log.info("transformation finished")
