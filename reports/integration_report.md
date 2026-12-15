# Integration report

Written by `src/integration.py`. Project countries: 68. Years: 20.

## Merge 1 (main): World Bank + UN
- Key: `iso3` + `year`. Cardinality: one to one (checked by `validate="one_to_one"`).
- Rows before: World Bank 1354, UN 1296.
  Country-years where that source had no value at all were left out first
  (World Bank 6, UN 64).
- Type: outer join, so a row found in only one source is kept.

| rows_found_in | rows |
|---|---|
| both sources | 1296 |
| World Bank only | 58 |
| UN only | 0 |

- Rows after: 1354

## Merge 2: + Wikipedia HDI
- Key: `iso3`. Cardinality: many to one (checked by `validate="many_to_one"`).
- Why not by year: the page gives HDI for 2025 only. Joining by year would
  leave HDI empty in all the other years, so it is a fact about the country and the
  year is written in the column name.
- Rows before: 1354. Rows after: 1354. Rows that received an HDI value: 1354.

## Countries missing from a whole source
| source | countries with no data |
|---|---|
| UN | none |
| Wikipedia | none |
| World Bank | none |

## Countries with no data for one indicator
| source | indicator | countries | names |
|---|---|---|---|
| UN | extreme_poverty_pct | 7 | Bahrain, Eritrea, Kuwait, Libya, Oman, Saudi Arabia, Somalia |
| UN | preprimary_participation_pct | 8 | Democratic Republic of the Congo, Djibouti, Libya, Mozambique, Mauritania, Malawi, Somalia, Tunisia |
| World Bank | income_per_person | 3 | Eritrea, South Sudan, Yemen |
| World Bank | primary_completion_rate | 4 | Djibouti, Gabon, Libya, Somalia |
| World Bank | secondary_enrolment_gross | 2 | Djibouti, Equatorial Guinea |

Details for every country and indicator: `data/final/missing_coverage_report.csv`
