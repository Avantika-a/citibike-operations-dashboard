"""Clean the raw trip CSVs, run the analysis SQL, save results, charts and a Parquet file for the dashboard."""
from pathlib import Path

import duckdb

from src.sql_runner import run_all
from src.viz_style import plt, SERIES, DIVERGING, INK_2, finish

ROOT = Path(__file__).parent
PROCESSED = ROOT / "data" / "processed"
IMG = ROOT / "images"


def build():
    PROCESSED.mkdir(parents=True, exist_ok=True)
    IMG.mkdir(exist_ok=True)
    con = duckdb.connect()
    con.execute((ROOT / "sql" / "00_clean.sql").read_text())
    con.execute(f"COPY trips TO '{(PROCESSED / 'trips.parquet').as_posix()}' (FORMAT parquet)")
    con.execute(f"COPY stations TO '{(PROCESSED / 'stations.parquet').as_posix()}' (FORMAT parquet)")
    r = run_all(con, ROOT / "sql" / "queries.sql", ROOT / "results")
    charts(r)
    return r


def charts(r):
    # Hourly demand on weekdays vs weekends, members vs casual riders (small multiples, shared y)
    h = r["hourly_demand"]
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.6), sharey=True)
    for ax, wk, title in zip(axes, [False, True], ["Weekdays", "Weekends"]):
        for color, who in zip(SERIES, ["member", "casual"]):
            g = h[(h.is_weekend == wk) & (h.member_casual == who)]
            ax.plot(g["hour"], g["avg_trips_per_day"], color=color, label=who.capitalize())
        ax.set_title(title, fontsize=11)
        ax.set_xticks(range(0, 24, 3))
        ax.set_xlabel("Hour trip started")
    axes[0].set_ylabel("Avg trips per day")
    axes[0].legend(loc="upper left")
    fig.suptitle("Trips by hour of day, members vs casual riders", x=0.01, ha="left", fontweight="bold", fontsize=12)
    finish(fig, IMG / "hourly_demand.png")

    # Weekday-morning imbalance: diverging bars (blue gains bikes, red loses bikes)
    m = r["morning_imbalance"].sort_values("avg_net_bikes_per_weekday_morning")
    v = m["avg_net_bikes_per_weekday_morning"]
    fig, ax = plt.subplots(figsize=(9, 4.4))
    ax.barh(m["station_name"], v, color=[DIVERGING(0.9) if x < 0 else DIVERGING(0.08) for x in v], height=0.6)
    for y, x in enumerate(v):
        ax.text(x, y, f" {x:+.0f} " if x > 0 else f" {x:+.0f} ", va="center", ha="left" if x > 0 else "right",
                fontsize=9, color=INK_2)
    ax.axvline(0, color="#c2c2c2", linewidth=1)
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", visible=True)
    ax.set_xlim(v.min() * 1.4, v.max() * 1.2)
    ax.set_xlabel("Average net bikes per weekday morning (arrivals minus departures, 7-10am)")
    ax.set_title("Stations that fill up or empty out on weekday mornings")
    finish(fig, IMG / "morning_imbalance.png", "Positive = bikes pile up (docks fill); negative = station runs out of bikes.")

    # Daily trips by rider type (stacked area would hide the casual trend; two lines)
    d = r["daily_trips"]
    fig, ax = plt.subplots(figsize=(9, 3.4))
    ax.plot(d["day"], d["member_trips"], color=SERIES[0])
    ax.plot(d["day"], d["casual_trips"], color=SERIES[1])
    ax.text(d["day"].iloc[-1], d["member_trips"].iloc[-1], "  Member", va="center", fontsize=9)
    ax.text(d["day"].iloc[-1], d["casual_trips"].iloc[-1], "  Casual", va="center", fontsize=9)
    ax.set_ylim(0)
    ax.set_ylabel("Trips")
    ax.set_title("Daily trips by rider type")
    fig.autofmt_xdate()
    finish(fig, IMG / "daily_trips.png")


if __name__ == "__main__":
    res = build()
    for k in ["data_quality", "kpis", "rider_profile", "morning_imbalance", "top_routes"]:
        print(f"\n== {k}\n{res[k].to_string(index=False)}")
