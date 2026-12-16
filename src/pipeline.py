"""Runs the whole project with one command, from the project folder:

    python src/pipeline.py                     everything (downloads only what is missing)
    python src/pipeline.py --offline           everything from the saved raw files, no internet
    python src/pipeline.py --stage cleaning    one stage only, from saved data
    python src/pipeline.py --trace EGY 2015    where did this final row come from?
    python src/pipeline.py --sample            live API test: 10 records, nothing saved
"""
import argparse
import re
import sys

import pandas as pd

sys.dont_write_bytecode = True      # keep __pycache__ out of the project folder

import analysis
import cleaning
import ingestion
import integration
import text_processing
import transformation
import validation
from ingestion import FINAL, INTERIM, REPORTS, ROOT, log, read_table, save_table, to_markdown


# ---------- last stage: publishing ----------
def describe_columns(cfg):
    """column -> (meaning, unit, source)"""
    year = cfg["wikipedia"]["hdi_year"]
    wb, un, wiki = "World Bank WDI", "UN SDG API", "Wikipedia (UNDP HDI)"
    wiki_years = cfg["wikipedia"]["periods"]
    codes = {name: code for part in (cfg["worldbank"]["indicators"], cfg["un_sdg"]["series"])
             for code, name in part.items()}
    text = {
        "iso3": ("Country code, ISO 3166-1 alpha-3", "", "config.yaml"),
        "country": ("Country name", "", wiki),
        "region": ("UN subregion in Africa, or Middle East", "", "config.yaml"),
        "year": ("Calendar year", "year", ""),
        "income_per_person": ("GDP per capita, PPP", "constant international $", wb),
        "life_expectancy": ("Life expectancy at birth, both sexes", "years", wb),
        "internet_users_pct": ("Individuals using the internet", "% of population", wb),
        "primary_completion_rate": ("Primary completion rate (can pass 100: includes late pupils)",
                                    "% of the age group", wb),
        "secondary_enrolment_gross": ("Secondary enrolment, gross (can pass 100: includes pupils of other ages)",
                                      "% of the age group", wb),
        "preprimary_participation_pct": ("Participation in organized learning, one year before primary",
                                         "%", un),
        "under5_mortality": ("Deaths before age 5", "per 1,000 live births", un),
        "extreme_poverty_pct": ("Population below the international poverty line", "%", un),
        "internet_users_pct_un": ("Individuals using the internet, UN copy (used for checking)",
                                  "% of population", un),
        f"hdi_{year}": (f"Human Development Index, {year}", "0 to 1", wiki),
        f"hdi_rank_{year}": (f"World HDI rank, {year}", "1 is best", wiki),
        "hdi_rank_change": (f"Change in world HDI rank, {wiki_years['rank_change']}, as shown on the page", "places, + is better", wiki),
        "hdi_growth_pct": (f"Average annual HDI growth, {wiki_years['growth']}, as shown on the page", "% per year", wiki),
        "hdi_group": ("Section of the page the country is in", "", wiki),
        "filled_values": ("How many values in this row were filled by the gap rule", "count", "pipeline")}
    return {c: (*v, codes.get(c, "")) for c, v in text.items()}


def publish(cfg):
    data = read_table(INTERIM / "merged.csv")
    numbers = data.select_dtypes("float").columns
    data[numbers] = data[numbers].round(4)
    save_table(data, FINAL / "country_development_profiles.csv")

    meaning = describe_columns(cfg)
    dictionary = pd.DataFrame([
        {"column": c, "type": str(data[c].dtype), "meaning": meaning[c][0], "unit": meaning[c][1],
         "source": meaning[c][2], "source_code": meaning[c][3],
         "missing_%": round(data[c].isna().mean() * 100, 1), "example": data[c].dropna().iloc[0]}
        for c in data.columns])
    save_table(dictionary, FINAL / "data_dictionary.csv")

    # put the real numbers in the README, between its AUTO markers
    counts = read_table(REPORTS / "row_counts.csv")
    notes = (REPORTS / "visualization_notes.md").read_text(encoding="utf-8")
    findings = re.findall(r"## (\S+)\n!\[.*?\]\(.*?\)\n\n(.+)", notes)
    parts = {
        "ROWS": f"{to_markdown(counts)}\n\nFinal dataset: **{len(data)} rows, {data.shape[1]} columns** "
                f"({data['iso3'].nunique()} countries, {data['year'].min()} to {data['year'].max()}).",
        "FIGURES": "\n".join(f"{i}. **{name[2:].replace('_', ' ')}**: {finding}"
                             for i, (name, finding) in enumerate(findings, 1))}
    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    for key, value in parts.items():
        text = re.sub(rf"(<!-- AUTO:{key} -->\n).*?(<!-- END:{key} -->)",
                      lambda m: m.group(1) + value + "\n" + m.group(2), text, flags=re.S)
    readme.write_text(text, encoding="utf-8")
    log.info("published: %d rows, %d columns", *data.shape)


STAGES = {
    "ingestion": ingestion.run,
    "transformation": transformation.run,
    "cleaning": cleaning.run,
    "text": text_processing.run,
    "integration": integration.run,
    "analysis": analysis.run,
    "validation": validation.run,
    "publishing": publish,
}


def live_sample(cfg):
    series = next(iter(cfg["un_sdg"]["series"]))
    r = ingestion.fetch(f"{cfg['un_sdg']['base_url']}/Series/Data", cfg,
                        params=ingestion.un_params(cfg, series, 1, page_size=10))
    print(pd.json_normalize(r.json()["data"])[["geoAreaName", "timePeriodStart", "series", "value"]])


def main():
    parser = argparse.ArgumentParser(description="Africa & MENA development profiles")
    parser.add_argument("--offline", action="store_true", help="use saved raw files only")
    parser.add_argument("--stage", choices=STAGES, help="run one stage only")
    parser.add_argument("--trace", nargs=2, metavar=("ISO3", "YEAR"), help="trace one final row")
    parser.add_argument("--sample", action="store_true", help="live API test, 10 records")
    args = parser.parse_args()

    ingestion.setup_logging()
    cfg = ingestion.load_config()
    if args.trace:
        return validation.trace(cfg, args.trace[0].upper(), int(args.trace[1]))
    if args.sample:
        return live_sample(cfg)
    try:
        for name in [args.stage] if args.stage else STAGES:
            log.info("===== %s =====", name.upper())
            if name == "ingestion":
                ingestion.run(cfg, offline=args.offline)
            else:
                STAGES[name](cfg)
    except Exception:
        log.exception("pipeline stopped")
        sys.exit(1)
    log.info("finished")


if __name__ == "__main__":
    main()
