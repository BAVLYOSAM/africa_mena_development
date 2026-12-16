# Validation report

Written by `src/validation.py`. Passed: 15 of 15 checks.

| check | passed | failing_rows |
|---|---|---|
| country + year is unique | True | 0 |
| no missing country code, name, region or year | True | 0 |
| all 68 project countries are present, and no other | True | 0 |
| years are between 2006 and 2025 | True | 0 |
| no invalid dates: every source year, and every download time (UTC) | True | 0 |
| percentages are between 0 and 100 | True | 0 |
| life expectancy is between 30 and 90 years | True | 0 |
| other numbers are inside the limits in config.yaml | True | 0 |
| HDI is between 0 and 1 | True | 0 |
| a better HDI rank never has a lower HDI | True | 0 |
| no filled gap is longer than 3 years | True | 0 |
| published rows + empty rows = countries x years | True | 0 |
| raw rows = kept + rejected, in every source | True | 0 |
| World Bank and UN internet values agree (under 5% of rows differ by more than 5 points) | True | 0 |
| raw files match the manifest hashes | True | 0 |

## Row counts
| source | raw_rows | rejected_rows | kept_rows | reconciles |
|---|---|---|---|---|
| World Bank | 398468 | 398128 | 340 | True |
| UN SDG API | 36516 | 33219 | 3297 | True |
| Wikipedia | 199 | 131 | 68 | True |

One World Bank raw row is one country + indicator with all its years. One UN raw row is one value.

## Summary of the final numbers
| column | count | min | 50% | max |
|---|---|---|---|---|
| income_per_person | 1288.0 | 857.99 | 5422.82 | 149025.12 |
| life_expectancy | 1292.0 | 31.53 | 63.65 | 84.58 |
| internet_users_pct | 1249.0 | 0.23 | 19.23 | 100.0 |
| primary_completion_rate | 922.0 | 22.79 | 77.63 | 156.17 |
| secondary_enrolment_gross | 805.0 | 3.35 | 57.74 | 122.16 |
| preprimary_participation_pct | 680.0 | 1.61 | 51.28 | 100.0 |
| under5_mortality | 1292.0 | 3.34 | 53.56 | 363.09 |
| extreme_poverty_pct | 308.0 | 0.0 | 35.28 | 85.3 |
| internet_users_pct_un | 1249.0 | 0.2 | 19.2 | 100.0 |
| hdi_2025 | 1354.0 | 0.41 | 0.6 | 0.95 |
| hdi_rank_2025 | 1354.0 | 12.0 | 154.0 | 193.0 |
| hdi_rank_change | 1354.0 | -24.0 | 1.0 | 11.0 |
| hdi_growth_pct | 1334.0 | -1.1 | 0.79 | 2.04 |
| filled_values | 1354.0 | 0.0 | 0.0 | 4.0 |
