"""STAGE 1 - INGESTION (Data Discovery)

Downloads the 3 raw sources, saves them untouched, and writes the data quality report.
    World Bank  -> data/raw/worldbank/   (CSV file in a ZIP)
    UN SDG API  -> data/raw/un_sdg/      (JSON, one file per page)
    Wikipedia   -> data/raw/wikipedia/   (HTML page, scraped once)

The small helpers every stage needs (config, log, manifest, change log) are at the top.
"""
import csv
import hashlib
import json
import logging
import re
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.robotparser import RobotFileParser

import pandas as pd
import requests
import yaml
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
INTERIM = ROOT / "data" / "interim"
REJECTED = ROOT / "data" / "rejected"
FINAL = ROOT / "data" / "final"
REPORTS = ROOT / "reports"
FIGURES = REPORTS / "figures"
MANIFEST = RAW / "MANIFEST.csv"
MANIFEST_COLUMNS = ["file", "source_url", "retrieved_at_utc", "sha256", "rows", "notes"]
CHANGELOG = REPORTS / "cleaning_changelog.csv"

log = logging.getLogger("pipeline")


# ====================================================================
# HELPERS USED BY EVERY STAGE
# ====================================================================
def load_config():
    return yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))


def setup_logging():
    """Write messages to the screen and to logs/pipeline.log, with UTC times."""
    for folder in (RAW, INTERIM, REJECTED, FINAL, FIGURES, ROOT / "logs"):
        folder.mkdir(parents=True, exist_ok=True)
    if log.handlers:          # already set up (a notebook cell was run twice)
        return
    fmt = logging.Formatter("%(asctime)sZ %(levelname)s %(message)s", "%Y-%m-%dT%H:%M:%S")
    fmt.converter = time.gmtime
    for handler in (logging.StreamHandler(sys.stdout),
                    logging.FileHandler(ROOT / "logs" / "pipeline.log", encoding="utf-8")):
        handler.setFormatter(fmt)
        log.addHandler(handler)
    log.setLevel(logging.INFO)


def project_years(cfg):
    return list(range(cfg["years"]["start"], cfg["years"]["end"] + 1))


def save_table(df, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8")
    log.info("saved %s (%d rows)", path.relative_to(ROOT).as_posix(), len(df))


def read_table(path):
    """keep_default_na=False: only an empty cell is missing, never the text 'NA'."""
    if not path.exists():
        raise FileNotFoundError(f"{path.name} not found: run the earlier stages first")
    return pd.read_csv(path, keep_default_na=False, na_values=[""])


def save_changes(stage, changes):
    """Write one stage's steps to the change log. Running a stage again replaces its old lines.
    changes: list of (step, column, rule, rows_affected, before/after example)"""
    new = pd.DataFrame(changes, columns=["step", "column", "rule", "rows_affected",
                                         "before_after_example"])
    new["step"] = stage + "." + new["step"]
    if CHANGELOG.exists():
        old = read_table(CHANGELOG)
        new = pd.concat([old[~old["step"].str.startswith(stage + ".")], new])
    new.to_csv(CHANGELOG, index=False, encoding="utf-8")


def to_markdown(df):
    """A DataFrame as a Markdown table, for the reports."""
    lines = ["| " + " | ".join(map(str, df.columns)) + " |", "|" + "---|" * len(df.columns)]
    for row in df.itertuples(index=False):
        lines.append("| " + " | ".join("" if pd.isna(v) else str(v) for v in row) + " |")
    return "\n".join(lines)


# ====================================================================
# MANIFEST: proves that raw files were never edited
# ====================================================================
def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_manifest():
    if not MANIFEST.exists():
        return []
    with open(MANIFEST, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def add_to_manifest(path, url, rows, notes=""):
    is_new = not MANIFEST.exists()
    with open(MANIFEST, "a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, MANIFEST_COLUMNS)
        if is_new:
            writer.writeheader()
        writer.writerow({
            "file": path.relative_to(RAW).as_posix(), "source_url": url,
            "retrieved_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sha256": sha256_of(path), "rows": rows, "notes": notes})


def find_raw(prefix):
    """Saved raw files whose manifest name starts with prefix."""
    return [RAW / m["file"] for m in read_manifest()
            if m["file"].startswith(prefix) and (RAW / m["file"]).exists()]


def verify_manifest():
    """Hash every raw file again and compare. Returns True when all match."""
    entries = read_manifest()
    bad = [m["file"] for m in entries
           if not (RAW / m["file"]).exists() or sha256_of(RAW / m["file"]) != m["sha256"]]
    for name in bad:
        log.error("missing or changed raw file: %s", name)
    log.info("manifest check: %d of %d files OK", len(entries) - len(bad), len(entries))
    return bool(entries) and not bad


def new_path(folder, name, ext):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    (RAW / folder).mkdir(parents=True, exist_ok=True)
    return RAW / folder / f"{name}_{today}.{ext}"


# ====================================================================
# HTTP: one function for every request, with timeout and retries
# ====================================================================
def make_headers(cfg):
    email = (cfg["contact_email"] or "").strip()
    if "@" not in email:
        raise ValueError("Write your email in config.yaml (contact_email) before downloading.")
    return {"User-Agent": f"HNU-DSC412-student-project/1.0 (contact: {email})"}


def fetch(url, cfg, params=None, save_to=None):
    """GET a URL. Retries connection problems, 429 and 5xx; other 4xx errors stop at once.
    With save_to, the body is streamed to disk (needed for the 270 MB World Bank file)."""
    http = cfg["http"]
    for attempt in range(1, http["max_retries"] + 1):
        try:
            with requests.get(url, params=params, headers=make_headers(cfg),
                              timeout=http["timeout_seconds"], stream=bool(save_to)) as r:
                if r.status_code == 429 or r.status_code >= 500:
                    raise requests.ConnectionError(f"HTTP {r.status_code}")
                r.raise_for_status()
                if save_to is None:
                    r.content           # read the body before the connection closes
                    return r
                part = save_to.with_name(save_to.name + ".part")
                with open(part, "wb") as f:
                    for chunk in r.iter_content(1024 * 1024):
                        f.write(chunk)
                expected = int(r.headers.get("Content-Length", 0))
                if expected and part.stat().st_size != expected:
                    raise requests.ConnectionError("file is incomplete")
                part.replace(save_to)   # gets its real name only when complete
                return r
        except (requests.ConnectionError, requests.Timeout,
                requests.exceptions.ChunkedEncodingError) as error:
            if attempt == http["max_retries"]:
                raise
            wait = http["backoff_seconds"] * 2 ** (attempt - 1)
            log.warning("attempt %d failed (%s), retrying in %ss", attempt, error, wait)
            time.sleep(wait)


# ====================================================================
# SOURCE 1: WORLD BANK (file)
# ====================================================================
def open_wdi(zip_path):
    """Return (zip, data file name, number of metadata lines above the header)."""
    z = zipfile.ZipFile(zip_path)
    name = next(n for n in z.namelist() if Path(n).name.lower() in ("wdicsv.csv", "wdidata.csv"))
    with z.open(name) as f:
        for skip, line in enumerate(f):
            if b"Country Name" in line and b"Indicator Code" in line:
                return z, name, skip
            if skip > 50:
                break
    raise ValueError("header row not found in the World Bank file")


def download_worldbank(cfg):
    if find_raw("worldbank/"):
        log.info("World Bank: already saved, skipped")
        return
    # fresh copy from GitHub: the file is too big for the repository, but the manifest has its
    # link and hash, so the same file is downloaded again and must match
    entry = next((m for m in read_manifest() if m["file"].startswith("worldbank/")), None)
    if entry:
        path = RAW / entry["file"]
        path.parent.mkdir(parents=True, exist_ok=True)
        log.info("World Bank: in the manifest but not on disk, downloading about 270 MB")
        fetch(entry["source_url"], cfg, save_to=path)
        if sha256_of(path) != entry["sha256"]:
            raise ValueError("the downloaded World Bank file is not the one in the manifest")
        return
    url = cfg["worldbank"]["url"]
    path = new_path("worldbank", "WDI_CSV", "zip")
    log.info("World Bank: downloading about 270 MB, please wait")
    fetch(url, cfg, save_to=path)
    z, name, skip = open_wdi(path)
    with z:
        rows = len(pd.read_csv(z.open(name), skiprows=skip, usecols=["Country Code"]))
    add_to_manifest(path, url, rows, f"rows of {name}; {skip} lines above the header")
    log.info("World Bank: saved, %d rows", rows)


def read_worldbank(cfg):
    """Raw wide table: one row per country + indicator, one column per year."""
    years = [str(y) for y in project_years(cfg)]
    wanted = ["Country Name", "Country Code", "Indicator Name", "Indicator Code"] + years
    z, name, skip = open_wdi(find_raw("worldbank/")[0])
    with z:
        df = pd.read_csv(z.open(name), skiprows=skip, usecols=lambda c: c in wanted,
                         keep_default_na=False, na_values=[""])
    df.insert(0, "raw_row", df.index + 1)     # so any value can be traced back to the raw file
    return df


def read_worldbank_groups():
    """Codes that are groups ('Africa Eastern and Southern', 'World'), not countries.
    In the file WDICountry.csv, inside the same ZIP, a group has no Region."""
    with zipfile.ZipFile(find_raw("worldbank/")[0]) as z:
        name = next((n for n in z.namelist() if Path(n).name.lower() == "wdicountry.csv"), None)
        if name is None:
            log.warning("WDICountry.csv not found: groups will be rejected as 'not in scope'")
            return set()
        df = pd.read_csv(z.open(name), keep_default_na=False, na_values=[""],
                         usecols=["Country Code", "Region"])
    return set(df.loc[df["Region"].isna(), "Country Code"])


# ====================================================================
# SOURCE 2: UN SDG API (paged JSON)
# ====================================================================
def un_params(cfg, series, page, page_size=None):
    # timePeriod is repeated once per year. timePeriodStart/timePeriodEnd looked right
    # but returned only the first year when we tested them.
    return {"seriesCode": series, "timePeriod": project_years(cfg),
            "pageSize": page_size or cfg["un_sdg"]["page_size"], "page": page}


def download_un(cfg):
    base = cfg["un_sdg"]["base_url"]
    if not find_raw("un_sdg/geoareas_"):
        r = fetch(f"{base}/GeoArea/List", cfg)
        path = new_path("un_sdg", "geoareas", "json")
        path.write_bytes(r.content)
        add_to_manifest(path, r.url, len(r.json()), "UN country codes and names")

    for series in cfg["un_sdg"]["series"]:
        page, total_pages = 1, 1
        while page <= total_pages:
            saved = find_raw(f"un_sdg/{series}_p{page:03d}_")
            if saved:                                   # resume after an interruption
                body = json.loads(saved[0].read_bytes())
            else:
                r = fetch(f"{base}/Series/Data", cfg, params=un_params(cfg, series, page))
                body = r.json()
                path = new_path("un_sdg", f"{series}_p{page:03d}", "json")
                path.write_bytes(r.content)
                add_to_manifest(path, r.url, len(body["data"]),
                                f"page {page} of {body['totalPages']}")
                log.info("UN %s: page %d of %d", series, page, body["totalPages"])
                time.sleep(cfg["http"]["delay_seconds"])
            total_pages = body["totalPages"]
            page += 1
        got = sum(len(json.loads(p.read_bytes())["data"]) for p in find_raw(f"un_sdg/{series}_p"))
        if got != body["totalElements"]:
            raise ValueError(f"{series}: saved {got} rows, API reports {body['totalElements']}")
        log.info("UN %s: complete, %d rows", series, got)


def read_un(cfg):
    """All saved pages in one table. json_normalize opens the nested 'dimensions' into columns."""
    pages = []
    for series in cfg["un_sdg"]["series"]:
        for path in find_raw(f"un_sdg/{series}_p"):
            df = pd.json_normalize(json.loads(path.read_bytes())["data"])
            df.insert(0, "raw_file", path.name)
            df.insert(1, "raw_row", range(1, len(df) + 1))
            pages.append(df)
    return pd.concat(pages, ignore_index=True)


def read_un_names():
    """UN area code -> UN area name."""
    areas = json.loads(find_raw("un_sdg/geoareas_")[0].read_bytes())
    return {int(a["geoAreaCode"]): a["geoAreaName"] for a in areas}


# ====================================================================
# SOURCE 3: WIKIPEDIA (scraping)
# ====================================================================
def robots_allows(cfg, headers):
    r = fetch(cfg["wikipedia"]["robots_url"], cfg)
    parser = RobotFileParser()
    parser.parse(r.text.splitlines())
    return parser.can_fetch(headers["User-Agent"], cfg["wikipedia"]["url"])


def find_hdi_table(html):
    """The country table is the one that has both a Rank and a Country header."""
    for table in BeautifulSoup(html, "lxml").select("table.wikitable"):
        header = table.find("tr").get_text(" ", strip=True)
        if "Rank" in header and "Country" in header:
            return table
    raise ValueError("HDI country table not found: the page layout changed")


def download_wikipedia(cfg):
    if find_raw("wikipedia/"):
        log.info("Wikipedia: already cached, skipped")
        return
    url = cfg["wikipedia"]["url"]
    if not robots_allows(cfg, make_headers(cfg)):
        raise PermissionError("robots.txt does not allow this page")
    time.sleep(cfg["http"]["delay_seconds"])
    r = fetch(url, cfg)
    rows = len(find_hdi_table(r.content).find_all("tr"))
    revision = re.search(r'"wgRevisionId":(\d+)', r.text)
    path = new_path("wikipedia", "hdi", "html")
    path.write_bytes(r.content)
    add_to_manifest(path, url, rows,
                    f"page revision {revision.group(1) if revision else 'unknown'}; "
                    "rows include the header and section titles")
    log.info("Wikipedia: saved, %d table rows", rows)


def read_wikipedia():
    """HTML of the HDI country table, from the cached page only."""
    return find_hdi_table(find_raw("wikipedia/")[0].read_bytes())


# ====================================================================
# DATA QUALITY REPORT: what the raw data looks like, before any change
# ====================================================================
def write_quality_report(cfg):
    years = [str(y) for y in project_years(cfg)]
    wb = read_worldbank(cfg)
    ours = wb[wb["Indicator Code"].isin(list(cfg["worldbank"]["indicators"]))]
    wb_rows = []
    for code, part in ours.groupby("Indicator Code"):
        values = part[years].stack()
        wb_rows.append({"indicator": code, "rows": len(part),
                        "missing_%": round(part[years].isna().mean().mean() * 100, 1),
                        "min": round(values.min(), 2), "median": round(values.median(), 2),
                        "max": round(values.max(), 2)})
    per_year = (ours[years].isna().mean() * 100).round(1).rename_axis("year").reset_index(name="missing_%")

    un = read_un(cfg)
    number = pd.to_numeric(un["value"], errors="coerce")
    un_rows = un.assign(number=number).groupby("series").agg(
        rows=("value", "size"), areas=("geoAreaCode", "nunique"),
        first_year=("timePeriodStart", "min"), last_year=("timePeriodStart", "max"),
        not_a_number=("number", lambda s: int(s.isna().sum())),
        min=("number", "min"), median=("number", "median"), max=("number", "max")).round(2).reset_index()
    un_repeated = int(un.duplicated(["series", "geoAreaCode", "timePeriodStart"]).sum())

    hdi = read_wikipedia()
    cells = pd.Series([len(r.find_all(["th", "td"])) for r in hdi.find_all("tr")[1:]])

    text = f"""# Data quality report (raw data, before any change)

Written by `src/ingestion.py`. Years {years[0]} to {years[-1]}.

## 1. World Bank file
- {len(wb):,} rows: {wb['Country Code'].nunique()} countries and groups, {wb['Indicator Code'].nunique():,} indicators.
- Groups mixed with real countries: {len(read_worldbank_groups() & set(wb['Country Code']))}.
- Duplicate country + indicator rows: {int(wb.duplicated(['Country Code', 'Indicator Code']).sum())}.

Indicators we use (all countries and groups):

{to_markdown(pd.DataFrame(wb_rows))}

Missing share per year in these indicators (shows which years are nearly empty):

{to_markdown(per_year)}

## 2. UN SDG API
- {len(un):,} rows. Values arrive as text, so they are converted to numbers.
- Rows that repeat the same series + area + year: {un_repeated:,}. They are splits by sex, age or
  location, not true duplicates.

{to_markdown(un_rows)}

## 3. Wikipedia HDI table
- {len(cells)} rows under the header. Section title rows (one wide cell): {int((cells == 1).sum())}.
- Rows with fewer cells because tied countries share a merged cell: {int(((cells > 1) & (cells < 5)).sum())}.
- Arrow images instead of text: {len(hdi.find_all('img', alt=re.compile('Increase|Decrease|Steady')))}.
- Footnote markers: {len(hdi.select('sup.reference'))}.

Plots of the missing values and of the main numeric column are in `reports/figures/`.
"""
    (REPORTS / "data_quality_report.md").write_text(text, encoding="utf-8")
    log.info("saved reports/data_quality_report.md")


def run(cfg, offline=False):
    if not offline:
        make_headers(cfg)      # stop early if the email is missing
        download_wikipedia(cfg)
        download_un(cfg)
        download_worldbank(cfg)
    if not verify_manifest():
        raise ValueError("raw files are missing or were changed (see the log)")
    write_quality_report(cfg)
