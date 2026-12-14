"""Shared helpers used by every stage: config, paths, logging, change log,
rejected rows and file hashes."""
import hashlib
import logging
import time
from pathlib import Path

import pandas as pd
import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def load_config(path=None):
    """Read config.yaml and turn every entry of `paths` into an absolute Path."""
    config_path = Path(path) if path else PROJECT_ROOT / "config.yaml"
    with open(config_path, encoding="utf-8") as file:
        config = yaml.safe_load(file)
    config["paths"] = {k: PROJECT_ROOT / v for k, v in config["paths"].items()}
    for key in ["raw", "interim", "rejected", "final", "reports", "figures"]:
        config["paths"][key].mkdir(parents=True, exist_ok=True)
    config["paths"]["log_file"].parent.mkdir(parents=True, exist_ok=True)
    return config


def get_logger(config, name="pipeline"):
    """One logger for the whole run. Every timestamp is written in UTC."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)sZ | %(levelname)s | %(module)s | %(message)s",
                                  datefmt="%Y-%m-%dT%H:%M:%S")
    formatter.converter = time.gmtime          # UTC, not local Cairo time
    file_handler = logging.FileHandler(config["paths"]["log_file"], encoding="utf-8")
    file_handler.setFormatter(formatter)
    screen_handler = logging.StreamHandler()
    screen_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    logger.addHandler(screen_handler)
    return logger


def sha256_of(path):
    """Hash a file in chunks so large files do not fill the memory."""
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ChangeLog:
    """Collects one row per cleaning rule: step, column, rule, rows_affected,
    and one before/after example so a reader can see what the rule did."""

    def __init__(self):
        self.rows = []

    def add(self, step, column, rule, rows_affected, before="", after="", source=""):
        self.rows.append({
            "step_no": len(self.rows) + 1, "source": source, "step": step,
            "column": column, "rule": rule, "rows_affected": int(rows_affected),
            "before_example": str(before)[:120], "after_example": str(after)[:120],
        })

    def to_frame(self):
        return pd.DataFrame(self.rows, columns=[
            "step_no", "source", "step", "column", "rule", "rows_affected",
            "before_example", "after_example"])


class Rejects:
    """Rejected is not deleted: every dropped row is kept here with a reason."""

    def __init__(self):
        self.frames = {}

    def add(self, source, rows, reason):
        if len(rows) == 0:
            return
        rows = rows.copy()
        rows["reject_reason"] = reason
        self.frames.setdefault(source, []).append(rows)

    def count(self, source):
        return sum(len(f) for f in self.frames.get(source, []))

    def save(self, folder):
        counts = {}
        for source, frames in self.frames.items():
            table = pd.concat(frames, ignore_index=True)
            table.to_csv(Path(folder) / f"{source}_rejected.csv", index=False, encoding="utf-8")
            counts[source] = table["reject_reason"].value_counts().to_dict()
        return counts


def md_table(frame, floatfmt="{:.2f}", max_rows=60):
    """A small Markdown table writer (no extra library needed)."""
    frame = frame.head(max_rows)
    cells = [[floatfmt.format(v) if isinstance(v, float) else str(v) for v in row]
             for row in frame.itertuples(index=False)]
    header = "| " + " | ".join(map(str, frame.columns)) + " |"
    rule = "|" + "|".join("---" for _ in frame.columns) + "|"
    return "\n".join([header, rule] + ["| " + " | ".join(r) + " |" for r in cells])
