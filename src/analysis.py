"""STAGE 6 - ANALYSIS

1. 10-year change of every indicator, and the rank of each country inside its region.
2. The 6 required figures, drawn with pandas, and one finding under each of them.

Output: data/final/change_10_years.csv, reports/figures/, reports/visualization_notes.md
"""
import matplotlib
matplotlib.use("Agg")          # draw to files, no window needed
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from ingestion import FIGURES, FINAL, INTERIM, REPORTS, log, read_table, save_table

BLUE, ORANGE, GREY = "#257de0", "#f47230", "#666666"
COLORS = [BLUE, ORANGE, "#00b894", "#f2a600", "#ee7fac", "#008a17"]

plt.rcParams.update({
    "font.size": 10, "axes.titlesize": 12, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#c2c2c2",
    "axes.labelcolor": GREY, "xtick.color": GREY, "ytick.color": GREY,
    "axes.grid": True, "grid.color": "#e7e7e7", "grid.linewidth": 0.8, "axes.axisbelow": True,
    "savefig.dpi": 150, "savefig.bbox": "tight"})


# ---------- 10-year change ----------
def ten_year_change(cfg, data):
    """Value in the end year minus the value 10 years before. Income is compared in %,
    because +1000 dollars is huge for a poor country and small for a rich one."""
    end = cfg["analysis"]["end_year"]
    start = end - 10
    lower_is_better = cfg["analysis"]["lower_is_better"]
    parts = []
    for column in indicator_columns(cfg):
        table = data.pivot(index="iso3", columns="year", values=column)
        part = pd.DataFrame({"indicator": column, "start_year": start, "end_year": end,
                             "start_value": table.get(start), "end_value": table.get(end)})
        difference = part["end_value"] - part["start_value"]
        if column in cfg["analysis"]["percent_change"]:
            part["change"], part["change_unit"] = difference / part["start_value"] * 100, "%"
        else:
            part["change"], part["change_unit"] = difference, "same unit as the indicator"
        parts.append(part.rename_axis("iso3").reset_index())
    change = pd.concat(parts, ignore_index=True)
    change = data[["iso3", "country", "region"]].drop_duplicates().merge(change, on="iso3")

    # rank 1 = best improvement in the region; for mortality and poverty a fall is better
    improvement = change["change"].where(~change["indicator"].isin(lower_is_better), -change["change"])
    change["rank_in_region"] = (improvement.groupby([change["region"], change["indicator"]])
                                .rank(ascending=False, method="min").astype("Int64"))
    change = change.sort_values(["indicator", "region", "rank_in_region", "country"])
    save_table(change.round(3), FINAL / "change_10_years.csv")
    return change


def indicator_columns(cfg):
    return list(cfg["worldbank"]["indicators"].values()) + list(cfg["un_sdg"]["series"].values())


# ---------- figures ----------
def save_figure(ax, name):
    ax.figure.savefig(FIGURES / f"{name}.png")
    plt.close(ax.figure)
    log.info("saved reports/figures/%s.png", name)


def label_bars(ax, fmt):
    for bars in ax.containers:
        ax.bar_label(bars, fmt=fmt, padding=3, fontsize=8, color=GREY)


def fig_internet(cfg, data):
    codes = cfg["analysis"]["neighbours"]
    names = data.drop_duplicates("iso3").set_index("iso3")["country"]
    table = (data[data["iso3"].isin(codes)]
             .pivot(index="year", columns="iso3", values="internet_users_pct")
             .reindex(columns=codes).dropna(how="all").rename(columns=names))
    ax = table.plot(figsize=(9, 5), color=COLORS, linewidth=2, marker="o", markersize=3)
    ax.lines[0].set_linewidth(3.5)                     # Egypt stands out
    ax.set(title="Internet users in Egypt and 5 neighbours", xlabel="Year",
           ylabel="Internet users (% of population)", ylim=(0, 100))
    ax.set_xticks(range(int(table.index.min()), int(table.index.max()) + 1, 2))
    ax.legend(title="", frameon=False, loc="upper left")
    save_figure(ax, "1_internet_users_egypt_neighbours")
    egypt = table.iloc[:, 0].dropna()
    last = table.loc[egypt.index[-1]].dropna().sort_values(ascending=False)
    return (f"Internet use in {egypt.name} rose from {egypt.iloc[0]:.0f}% in {egypt.index[0]} to "
            f"{egypt.iloc[-1]:.0f}% in {egypt.index[-1]}. Only {len(last)} of the {len(codes)} countries "
            f"have a value for {egypt.index[-1]}: "
            + ", ".join(f"{name} {value:.0f}%" for name, value in last.items())
            + ". A broken line means missing years that were too long to fill.")


def fig_income_life(cfg, data):
    year = cfg["analysis"]["end_year"]
    part = data[data["year"] == year].dropna(subset=["income_per_person", "life_expectancy"])
    ax = part.plot.scatter(x="income_per_person", y="life_expectancy", logx=True, figsize=(9, 5.5),
                           s=55, color=BLUE, edgecolor="white", linewidth=1)
    for code in cfg["analysis"]["label_in_scatter"]:
        for row in part[part["iso3"] == code].itertuples():
            ax.annotate(row.country, (row.income_per_person, row.life_expectancy),
                        xytext=(6, 5), textcoords="offset points", fontsize=8, color="#191919")
    ax.set(title=f"Life expectancy against income per person, {year}",
           xlabel="Income per person (GDP per capita, PPP, constant international $, log scale)",
           ylabel="Life expectancy (years)")
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    save_figure(ax, "2_life_expectancy_vs_income")
    log_r = np.corrcoef(np.log10(part["income_per_person"]), part["life_expectancy"])[0, 1]
    plain_r = part["income_per_person"].corr(part["life_expectancy"])
    return (f"Across {len(part)} countries, life expectancy follows the logarithm of income "
            f"(correlation {log_r:.2f}) compared with {plain_r:.2f} for plain income. "
            "This shows a relation, not a cause.")


def fig_missing_indicator(cfg, before):
    share = (before[indicator_columns(cfg)].isna().mean() * 100).sort_values()
    ax = share.plot.barh(figsize=(9, 5), color=BLUE, width=0.7)
    ax.set(title="Share of missing values per indicator (source data)",
           xlabel="Missing country-years (%)", ylabel="", xlim=(0, 105))
    ax.grid(axis="y", visible=False)
    label_bars(ax, "%.1f")
    save_figure(ax, "3_missing_per_indicator")
    return (f"The emptiest indicator is {share.index[-1]} ({share.iloc[-1]:.0f}% missing) and the most "
            f"complete is {share.index[0]} ({share.iloc[0]:.0f}%).")


def fig_missing_before_after(cfg, before, after):
    columns = indicator_columns(cfg)
    size = len(before)
    share = pd.DataFrame({"Before cleaning": before[columns].isna().mean() * 100,
                          "After cleaning": (size - after[columns].notna().sum()) / size * 100})
    share = share.sort_values("Before cleaning")
    ax = share.plot.barh(figsize=(9, 6.5), color=[ORANGE, BLUE], width=0.75)
    ax.set(title="Share of missing values per column, before and after cleaning",
           xlabel=f"Missing country-years (% of {size})", ylabel="", xlim=(0, 105))
    ax.grid(axis="y", visible=False)
    label_bars(ax, "%.1f")
    handles, labels = ax.get_legend_handles_labels()
    ax.legend(handles[::-1], labels[::-1], frameon=False, loc="lower right")
    save_figure(ax, "4_missing_before_after")
    drop = share["Before cleaning"] - share["After cleaning"]
    return (f"Filling short gaps helped {drop.idxmax()} most (from {share.loc[drop.idxmax(), 'Before cleaning']:.0f}% "
            f"to {share.loc[drop.idxmax(), 'After cleaning']:.0f}% missing). Long gaps stay empty on purpose. "
            "The figure shows the 9 indicators. Codes, names and years are never missing, and the only "
            f"HDI column with gaps is hdi_growth_pct ({after['hdi_growth_pct'].isna().mean() * 100:.1f}%).")


def fig_main_column(cfg, before, after):
    column = cfg["analysis"]["main_column"]
    table = pd.DataFrame({"Before cleaning": before[column].reset_index(drop=True),
                          "After cleaning": after[column].reset_index(drop=True)})
    ax = table.plot.box(figsize=(8, 5.5), widths=0.45, color=dict(boxes=BLUE, whiskers=BLUE,
                        medians=ORANGE, caps=BLUE), boxprops=dict(linewidth=2, color=BLUE),
                        medianprops=dict(linewidth=2), flierprops=dict(marker="o", markersize=5,
                        markeredgecolor=BLUE))
    ax.set(title="Life expectancy before and after cleaning", ylabel="Life expectancy (years)", xlabel="")
    ax.grid(axis="x", visible=False)
    save_figure(ax, "5_life_expectancy_before_after")
    low = cfg["cleaning"]["valid_range"][column][0]
    removed = int((before[column] < low).sum())
    return (f"Values below {low} years removed: {removed}, so the minimum moved from "
            f"{before[column].min():.1f} to {after[column].min():.1f}. The median was "
            f"{before[column].median():.1f} before and {after[column].median():.1f} years after.")


def fig_merge(counts):
    table = counts.set_index("rows_found_in")["rows"].sort_values(ascending=False)
    ax = table.plot.bar(figsize=(7.5, 5), color=BLUE, width=0.55, rot=0)
    ax.set(title="Main merge: rows matched and rows found in one source",
           xlabel="", ylabel="Country-year rows")
    ax.grid(axis="x", visible=False)
    label_bars(ax, "%d")
    save_figure(ax, "6_main_merge_match")
    return (f"{table['both sources'] / table.sum() * 100:.1f}% of the country-years were found in both sources; "
            f"{table['World Bank only']} came only from the World Bank and {table['UN only']} only from the UN.")


def run(cfg):
    data = read_table(INTERIM / "merged.csv")
    before = read_table(INTERIM / "before_cleaning.csv")
    counts = read_table(INTERIM / "merge_counts.csv")
    ten_year_change(cfg, data)

    notes = [("1_internet_users_egypt_neighbours", fig_internet(cfg, data)),
             ("2_life_expectancy_vs_income", fig_income_life(cfg, data)),
             ("3_missing_per_indicator", fig_missing_indicator(cfg, before)),
             ("4_missing_before_after", fig_missing_before_after(cfg, before, data)),
             ("5_life_expectancy_before_after", fig_main_column(cfg, before, data)),
             ("6_main_merge_match", fig_merge(counts))]
    text = "# Visualization notes\n\nWritten by `src/analysis.py`; every number comes from the data.\n"
    for name, finding in notes:
        text += f"\n## {name}\n![{name}](figures/{name}.png)\n\n{finding}\n"
    (REPORTS / "visualization_notes.md").write_text(text, encoding="utf-8")
    log.info("analysis finished")
