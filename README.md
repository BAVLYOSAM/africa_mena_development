# Africa & MENA Country Development Profiles

DSC 412 Data Wrangling, Winter 2026. Project 17.

## 1. Question
How did income, health, education and internet access change in 68 African and Middle Eastern countries from 2006 to 2025?
The result is one comparable table with one row per country and year.

## 2. Sources
| Source | What it contains | Main defects |
|---|---|---|
| World Bank, World Development Indicators (CSV in a ZIP) | income, life expectancy, internet users, primary completion, secondary enrolment | one column per year, regional totals mixed with countries, empty years |
| UN Sustainable Development Goals API (JSON) | pre-primary participation, under-5 mortality, extreme poverty, internet users | many pages, nested dimensions, different country names |
| Wikipedia, countries by HDI (scraped) | HDI value, rank and rank change for 2025 | arrows are images, merged cells, section titles inside the table |

More detail: [reports/source_evaluation.md](reports/source_evaluation.md)

## 3. How to run
Python 3.10 or newer. No API key is needed.

1. `pip install -r requirements.txt`
2. Write your email in `config.yaml` (`contact_email`).
3. `python src/pipeline.py`

| Command | What it does |
|---|---|
| `python src/pipeline.py --offline` | runs everything from the saved raw files, without internet |
| `python src/pipeline.py --stage cleaning` | runs one stage from saved data |
| `python src/pipeline.py --trace EGY 2015` | shows the raw records behind one final row |
| `python src/pipeline.py --sample` | live API test with 10 records |

Tests: `python -m pytest tests`

Stages, in order: ingestion, transformation, cleaning, text, integration, analysis, validation, publishing.

The World Bank ZIP (about 270 MB) is above GitHub's file limit, so it is not in the repository. The pipeline downloads it again from the link in `config.yaml`, and its hash is in `data/raw/MANIFEST.csv`.

## 4. Row counts
<!-- AUTO:ROWS -->
| source | raw_rows | rejected_rows | kept_rows | reconciles |
|---|---|---|---|---|
| World Bank | 398468 | 398128 | 340 | True |
| UN SDG API | 36516 | 33219 | 3297 | True |
| Wikipedia | 199 | 131 | 68 | True |

Final dataset: **1354 rows, 19 columns** (68 countries, 2006 to 2025).
<!-- END:ROWS -->

One World Bank raw row is one country and one indicator with **all its years**, so 340 kept rows = 68 countries x 5 indicators, and they hold 6,800 values (x 20 years). The other 398,128 rows are the indicators and areas we do not use. One UN raw row is a single value, and one Wikipedia raw row is one table row.

Rejected rows are in `data/rejected/`, each with a `reject_reason`.

## 5. Key cleaning decisions
1. **Regional totals are removed by code, not by name.** The World Bank file lists groups with no region in `WDICountry.csv`, so "Africa Eastern and Southern" cannot be mistaken for a country.
2. **Sources are joined by code, never by name.** World Bank names ("Egypt, Arab Rep.") and UN names ("Egypt") differ, but ISO3 and M49 codes do not.
3. **Wikipedia has no codes, so names are matched in 3 steps:** exact name, names reviewed by hand, then fuzzy match at 0.80 or more. Only one country is accepted by the fuzzy step: Cabo Verde = Cape Verde, with a score of exactly 0.80. The best wrong candidate scored 0.63, so any threshold from 0.64 to 0.80 gives the same result. The hand list exists because a close name can be the wrong country: the two Congos, for example. All doubtful names are in `reports/fuzzy_match_review.csv`.
4. **UN values use the national total only** (both sexes, all ages, all areas). Splits would repeat the same country and year.
5. **Gaps of 3 years or fewer are filled with a straight line between the two known years.** Longer gaps stay empty, because too much can change in that time. Years before the first value or after the last one are never filled.
6. **Extreme crisis-year values are removed:** life expectancy below 30 years and under-5 mortality above 400 per 1,000. Only the Central African Republic in 2009 and 2022 is affected (4 values). They are official one-year estimates, not typing errors, but one such year would distort a 10-year comparison. Each removed value then becomes a one-year gap, so rule 5 fills it (life expectancy 2009: 14.7 becomes 48.4). The new value means "a normal year between its neighbours", not what really happened that year. The removed values are in `data/rejected/out_of_range_values.csv`.
7. **Primary completion and secondary enrolment may pass 100%.** They are gross rates that count pupils outside the official age, so a value such as 104 is correct and is kept.
8. **HDI is joined by country only.** The page gives one year, so the year is in the column name (`hdi_2025`) and the same value repeats in all rows of a country, including 2006. It describes the country, not that row's year, so do not use it as a time series. `hdi_rank_change` (2020-2025) and `hdi_growth_pct` (average per year, 2010-2025) are read from the same page; we do not calculate them.

### Dates
Source years are read with the format `%Y` as UTC dates and then stored as whole numbers, because all sources are yearly. The UN API sends `2008.0`, so the final `.0` is removed first. A year that cannot be read is rejected and logged in `data/rejected/invalid_dates.csv` (it has no rows in the current data). Download times in the manifest and the log are in UTC.

## 6. Figures
<!-- AUTO:FIGURES -->
1. **internet users egypt neighbours**: Internet use in Egypt rose from 14% in 2006 to 75% in 2024. Only 4 of the 6 countries have a value for 2024: Saudi Arabia 100%, Jordan 96%, Libya 82%, Egypt 75%. A broken line means missing years that were too long to fill.
2. **life expectancy vs income**: Across 64 countries, life expectancy follows the logarithm of income (correlation 0.80) compared with 0.72 for plain income. This shows a relation, not a cause.
3. **missing per indicator**: The emptiest indicator is extreme_poverty_pct (85% missing) and the most complete is life_expectancy (5%).
4. **missing before after**: Filling short gaps helped primary_completion_rate most (from 42% to 32% missing). Long gaps stay empty on purpose. The figure shows the 9 indicators. Codes, names and years are never missing, and the only HDI column with gaps is hdi_growth_pct (1.5%).
5. **life expectancy before after**: Values below 30 years removed: 2, so the minimum moved from 14.7 to 31.5. The median was 63.6 before and 63.6 years after.
6. **main merge match**: 95.7% of the country-years were found in both sources; 58 came only from the World Bank and 0 only from the UN.
<!-- END:FIGURES -->

Images: `reports/figures/`

## 7. Limitations
- Many values are estimates made by the World Bank and the UN, not direct counts.
- The 10-year change depends on its start year. A country that was in a crisis in 2013 can rank high only because it recovered (Syria, for example).
- Extreme poverty comes from surveys that happen every few years, so most country-years are empty. We filled 104 values, always between two surveys with at most 3 empty years between them. This is an assumption: it cannot show a sudden change between two surveys. For exact work, leave out the filled values: all of them are listed in `data/interim/filled_values.csv`.
- Filled values are estimates. The column `filled_values` shows how many there are in each row.
- Removing the extreme values of the Central African Republic hides real crises, so this dataset should not be used to study them.
- 2025 is almost empty except for income.
- The Wikipedia page can be edited by anyone. We use one saved copy, and its revision number is in the manifest.
- The two internet columns are not independent evidence: their values are almost the same.

## 8. Team roles
| Member | Role | Files |
|---|---|---|
| (name) | 1. Files and profiling | `ingestion.py` (manifest, World Bank, quality report), `source_evaluation.md` |
| (name) | 2. API and integration | `ingestion.py` (UN API), `integration.py` |
| (name) | 3. Scraping and text | `ingestion.py` (Wikipedia), `text_processing.py` |
| (name) | 4. Cleaning | `cleaning.py` |
| (name) | 5. Transformation and figures | `transformation.py`, `analysis.py` |
| (name) | 6. Validation and publishing | `validation.py`, `pipeline.py`, `config.yaml`, `README.md`, `schedule.md` |
