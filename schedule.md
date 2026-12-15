# Schedule plan

## When
The sources change a few times a year, so the pipeline runs **once a month, on day 1 at 03:00**.

## Windows Task Scheduler
Replace the path with the project path, then run once in a terminal:

```
schtasks /Create /TN "DevelopmentProfiles" /SC MONTHLY /D 1 /ST 03:00 /TR "cmd /c cd /d C:\path\to\team_XX_africa_mena && python src\pipeline.py"
```

## Linux cron
```
0 3 1 * * cd /path/to/team_XX_africa_mena && python3 src/pipeline.py
```

## Getting new data
The pipeline skips raw files that are already saved. To refresh, start from a copy of the project with an empty `data/raw/`, and update the World Bank link in `config.yaml`. The old copy stays as it is, so old results can always be repeated.

## Retry plan
| Problem | What happens |
|---|---|
| Timeout, lost connection, HTTP 429 or 5xx | 4 attempts, waiting 2, 4 and 8 seconds between them |
| Still failing | the pipeline stops with exit code 1 and the error is in `logs/pipeline.log` |
| Run again | finished files are skipped, so it continues from the missing page or file |
| HTTP 404 or 403 | no retry, because the link is wrong or blocked: check `config.yaml` |
| A validation check fails | nothing new is published, and the previous final dataset stays |
