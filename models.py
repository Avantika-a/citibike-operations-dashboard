"""Hourly bike-demand forecasting for Jersey City / Hoboken Citi Bike, July-October 2024.

Targets
  * system-wide departures per hour
  * departures per hour at the 20 busiest stations (what rebalancing crews plan against)

Validation: train on 1 Jul - 14 Oct, test on 15-31 Oct 2024 (never seen). Hyper-parameters picked on a
separate validation window (30 Sep - 14 Oct) before the final refit.

Features: hour, weekday, holiday, weather (temperature, rain, wind, humidity) and demand lags of 24 h and
168 h (the forecast is made a day ahead). Weather is the *observed* hourly weather from Open-Meteo; in
production you would use the weather forecast, so the reported accuracy is an upper bound on that part.
"""
import json
from pathlib import Path

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, r2_score

from src.viz_style import plt, SERIES, MUTED, finish

ROOT = Path(__file__).parent
RAW, RES, IMG, PROC = ROOT / "data" / "raw", ROOT / "results", ROOT / "images", ROOT / "data" / "processed"
PROC.mkdir(parents=True, exist_ok=True)
SEED = 42
VAL_START, TEST_START, END = pd.Timestamp("2024-09-30"), pd.Timestamp("2024-10-15"), pd.Timestamp("2024-11-01")
HOLIDAYS = {"2024-07-04", "2024-09-02", "2024-10-14"}


def load_hourly(con):
    files = [p.as_posix() for p in sorted((RAW / "history").glob("JC-*.csv")) + sorted(RAW.glob("JC-*.csv"))]
    con.execute(f"""CREATE TABLE trips AS SELECT start_station_id AS station, started_at
                    FROM read_csv_auto({files}, union_by_name = true)
                    WHERE date_diff('second', started_at, ended_at) BETWEEN 60 AND 10800
                      AND start_station_id IS NOT NULL
                      AND started_at >= '2024-07-01' AND started_at < '{END.date()}'""")
    top = con.execute("SELECT station FROM trips WHERE started_at < '2024-10-15' GROUP BY 1 ORDER BY count(*) DESC LIMIT 20").df().station.tolist()
    names = con.execute("""SELECT start_station_id AS station, any_value(start_station_name) AS station_name
                           FROM read_csv_auto('data/raw/JC-*.csv') GROUP BY 1""").df()
    hours = pd.date_range("2024-07-01", END - pd.Timedelta(hours=1), freq="h")
    sys_h = con.execute("SELECT date_trunc('hour', started_at) AS ts, count(*) AS trips FROM trips GROUP BY 1").df()
    system = pd.DataFrame({"ts": hours}).merge(sys_h, on="ts", how="left").fillna({"trips": 0}).assign(station="ALL")
    st_h = con.execute(f"""SELECT station, date_trunc('hour', started_at) AS ts, count(*) AS trips FROM trips
                           WHERE station IN {tuple(top)} GROUP BY 1, 2""").df()
    grid = pd.MultiIndex.from_product([top, hours], names=["station", "ts"]).to_frame(index=False)
    stations = grid.merge(st_h, on=["station", "ts"], how="left").fillna({"trips": 0})
    return system, stations, names


def weather():
    w = pd.read_csv(RAW / "history" / "weather_jersey_city.csv", skiprows=3)
    w.columns = ["ts", "temp_c", "rain_mm", "wind_kmh", "humidity"]
    w["ts"] = pd.to_datetime(w.ts)
    return w


def features(df, w):
    df = df.sort_values(["station", "ts"]).merge(w, on="ts", how="left")
    g = df.groupby("station")["trips"]
    for L in (24, 48, 168, 336):
        df[f"lag_{L}"] = g.shift(L)
    df["same_hour_2wk_mean"] = df[["lag_168", "lag_336"]].mean(axis=1)
    df["roll24_lag24"] = g.transform(lambda s: s.shift(24).rolling(24).mean())
    df["hour"] = df.ts.dt.hour
    df["dow"] = df.ts.dt.dayofweek
    df["weekend"] = (df.dow >= 5).astype(int)
    df["holiday"] = df.ts.dt.strftime("%Y-%m-%d").isin(HOLIDAYS).astype(int)
    df["raining"] = (df.rain_mm > 0.2).astype(int)
    df["rain_3h"] = df.groupby("station").rain_mm.transform(lambda s: s.rolling(3, min_periods=1).sum())
    df["station_cat"] = df.station.astype("category")
    return df.dropna(subset=["lag_336"])


FEATS = ["hour", "dow", "weekend", "holiday", "temp_c", "rain_mm", "rain_3h", "raining", "wind_kmh", "humidity",
         "lag_24", "lag_48", "lag_168", "lag_336", "same_hour_2wk_mean", "roll24_lag24"]


def fit_predict(tr, te, feats, params, rounds):
    cat = ["station_cat"] if "station_cat" in feats else []
    m = lgb.train(params, lgb.Dataset(tr[feats], tr.trips, categorical_feature=cat or "auto"), rounds)
    return m, np.maximum(m.predict(te[feats]), 0)


def evaluate(y, p):
    return {"r2": round(r2_score(y, p), 4), "mae": round(mean_absolute_error(y, p), 2),
            "wape_pct": round(float(np.abs(y - p).sum() / y.sum() * 100), 2)}


def run(df, feats, label, metrics):
    grid = [dict(objective="poisson", learning_rate=lr, num_leaves=nl, min_data_in_leaf=20, feature_fraction=0.9,
                 seed=SEED, verbose=-1) for lr in (0.03, 0.06) for nl in (15, 31, 63)]
    tr_v, va = df[df.ts < VAL_START], df[(df.ts >= VAL_START) & (df.ts < TEST_START)]
    scores = []
    for p in grid:
        for rounds in (300, 600, 1000):
            scores.append((evaluate(va.trips, fit_predict(tr_v, va, feats, p, rounds)[1])["wape_pct"], rounds, p))
    best_wape, best_rounds, best_p = min(scores, key=lambda s: s[0])
    # Final form chosen on validation: model alone, or blended 50/50 with the 2-week same-hour mean
    p_va = fit_predict(tr_v, va, feats, best_p, best_rounds)[1]
    blend_wape = evaluate(va.trips, 0.5 * p_va + 0.5 * va.same_hour_2wk_mean.to_numpy())["wape_pct"]
    w_model = 0.5 if blend_wape < best_wape else 1.0
    tr, te = df[df.ts < TEST_START], df[df.ts >= TEST_START].copy()
    m, p = fit_predict(tr, te, feats, best_p, best_rounds)
    te["forecast"] = w_model * p + (1 - w_model) * te.same_hour_2wk_mean.to_numpy()
    no_weather = [f for f in feats if f not in ("temp_c", "rain_mm", "rain_3h", "raining", "wind_kmh", "humidity")]
    _, p_nw = fit_predict(tr, te, no_weather, best_p, best_rounds)
    metrics[label] = {"model": evaluate(te.trips, te.forecast),
                      "ablation_without_weather": evaluate(te.trips, p_nw),
                      "baseline_same_hour_last_week": evaluate(te.trips, te.lag_168),
                      "baseline_2_week_same_hour_mean": evaluate(te.trips, te.same_hour_2wk_mean),
                      "chosen_params": {"learning_rate": best_p["learning_rate"], "num_leaves": best_p["num_leaves"],
                                        "rounds": best_rounds, "validation_wape_pct": best_wape,
                                        "validation_wape_blend_pct": blend_wape, "model_weight": w_model}}
    metrics[label]["lightgbm_only"] = evaluate(te.trips, p)
    return m, te


def main():
    con = duckdb.connect()
    system, stations, names = load_hourly(con)
    w = weather()
    metrics = {"train": "2024-07-01 to 2024-10-14", "test": "2024-10-15 to 2024-10-31 (17 days, hourly)",
               "weather_note": "observed weather used as a stand-in for a day-ahead weather forecast"}
    m_sys, te_sys = run(features(system, w), FEATS, "system_hourly", metrics)
    m_st, te_st = run(features(stations, w), FEATS + ["station_cat"], "top20_station_hourly", metrics)
    m_sys.save_model(RES / "demand_system_lgbm.txt")
    imp = pd.DataFrame({"feature": FEATS, "gain": m_sys.feature_importance("gain")})
    imp["gain_pct"] = (100 * imp.gain / imp.gain.sum()).round(2)
    imp.sort_values("gain_pct", ascending=False).to_csv(RES / "demand_feature_importance.csv", index=False)
    out = pd.concat([te_sys, te_st])[["station", "ts", "trips", "forecast", "lag_168", "temp_c", "rain_mm"]]
    out.merge(names, on="station", how="left").fillna({"station_name": "All stations"}) \
        .to_parquet(PROC / "demand_forecast_test.parquet", index=False)
    (RES / "model_metrics.json").write_text(json.dumps(metrics, indent=2))
    print(json.dumps(metrics, indent=2))

    fig, ax = plt.subplots(figsize=(10, 3.6))
    ax.plot(te_sys.ts, te_sys.trips, color=SERIES[0], linewidth=1.5, label="Actual")
    ax.plot(te_sys.ts, te_sys.forecast, color=SERIES[1], linewidth=1.5, label="Day-ahead forecast")
    ax.set_ylim(0)
    ax.set_ylabel("Trips started per hour")
    ax.legend(loc="upper left", ncol=2)
    r2 = metrics["system_hourly"]["model"]["r2"]
    ax.set_title(f"Jersey City Citi Bike: hourly demand forecast vs actual, 15-31 Oct 2024 (R² {r2:.3f})")
    fig.autofmt_xdate()
    finish(fig, IMG / "demand_forecast.png", "Trained on Jul 1 - Oct 14 only. Observed weather stands in for a weather forecast.")


if __name__ == "__main__":
    main()
