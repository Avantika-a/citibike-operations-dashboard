"""Citi Bike operations dashboard (Streamlit).

    python prepare.py          # once, after downloading data
    streamlit run app.py
"""
from pathlib import Path

import duckdb
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).parent
TRIPS = (ROOT / "data" / "processed" / "trips.parquet").as_posix()
STATIONS = (ROOT / "data" / "processed" / "stations.parquet").as_posix()
BLUE, ORANGE = "#257de0", "#f47230"
FONT = dict(family="Segoe UI, system-ui, sans-serif", color="#191919", size=13)

st.set_page_config(page_title="Citi Bike Operations", layout="wide")

if not Path(TRIPS).exists():
    st.error("No processed data yet. Run `python scripts/download_data.py` then `python prepare.py`.")
    st.stop()


@st.cache_resource
def connection():
    con = duckdb.connect()
    con.execute(f"CREATE VIEW trips AS SELECT * FROM '{TRIPS}'")
    con.execute(f"CREATE VIEW stations AS SELECT * FROM '{STATIONS}'")
    return con


con = connection()
lo, hi = con.execute("SELECT min(day), max(day) FROM trips").fetchone()


def style(fig, height=320):
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=70, b=10), font=FONT,
                      plot_bgcolor="white", paper_bgcolor="white", hovermode="x unified",
                      legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0))
    fig.update_xaxes(showgrid=False, linecolor="#c2c2c2")
    fig.update_yaxes(gridcolor="#e7e7e7", zeroline=False, rangemode="tozero")
    return fig


# ---- Filters (one row, above everything) ----
st.title("Citi Bike Operations — Jersey City & Hoboken")
f1, f2, f3 = st.columns([2, 1, 1])
dates = f1.date_input("Date range", (lo, hi), min_value=lo, max_value=hi)
riders = f2.multiselect("Rider type", ["member", "casual"], ["member", "casual"])
bikes = f3.multiselect("Bike type", ["classic_bike", "electric_bike"], ["classic_bike", "electric_bike"])
if len(dates) != 2 or not riders or not bikes:
    st.info("Pick a date range, at least one rider type and one bike type.")
    st.stop()

where = "day BETWEEN ? AND ? AND member_casual IN (SELECT unnest(?)) AND rideable_type IN (SELECT unnest(?))"
params = [dates[0], dates[1], riders, bikes]


def q(sql):
    """Run a query with the dashboard filters; {where} may appear more than once."""
    return con.execute(sql.replace("{where}", where), params * sql.count("{where}")).df()


# ---- KPI tiles ----
k = q("""SELECT count(*) AS trips, count(DISTINCT day) AS n_days,
         100.0 * count(*) FILTER (WHERE member_casual = 'member') / count(*) AS member_pct,
         100.0 * count(*) FILTER (WHERE rideable_type = 'electric_bike') / count(*) AS ebike_pct,
         median(duration_min) AS med_min, median(distance_km) FILTER (WHERE NOT round_trip) AS med_km
         FROM trips WHERE {where}""").iloc[0]
if k.trips == 0:
    st.warning("No trips match these filters.")
    st.stop()
c = st.columns(6)
c[0].metric("Trips", f"{k.trips:,.0f}")
c[1].metric("Trips per day", f"{k.trips / k.n_days:,.0f}")
c[2].metric("Member share", f"{k.member_pct:.1f}%")
c[3].metric("E-bike share", f"{k.ebike_pct:.1f}%")
c[4].metric("Median trip time", f"{k.med_min:.1f} min")
c[5].metric("Median distance", f"{k.med_km:.2f} km")

# ---- Demand ----
left, right = st.columns(2)
d = q("SELECT day, member_casual, count(*) AS trips FROM trips WHERE {where} GROUP BY ALL ORDER BY day")
fig = px.line(d, x="day", y="trips", color="member_casual", color_discrete_map={"member": BLUE, "casual": ORANGE},
              labels={"day": "", "trips": "Trips", "member_casual": ""}, title="Daily trips")
left.plotly_chart(style(fig), width='stretch')

h = q("""SELECT hour, CASE WHEN is_weekend THEN 'Weekend' ELSE 'Weekday' END AS daytype,
         count(*) / count(DISTINCT day) AS trips_per_day FROM trips WHERE {where} GROUP BY ALL ORDER BY hour""")
fig = px.line(h, x="hour", y="trips_per_day", color="daytype", color_discrete_map={"Weekday": BLUE, "Weekend": ORANGE},
              labels={"hour": "Hour trip started", "trips_per_day": "Avg trips per day", "daytype": ""},
              title="Average trips by hour")
fig.update_traces(hovertemplate="%{y:.0f}")
right.plotly_chart(style(fig), width='stretch')

# ---- Station map: net flow (rebalancing) ----
st.subheader("Where do bikes pile up or run out?")
morning = st.toggle("Weekday mornings only (7–10am)", value=False)
extra = " AND NOT is_weekend AND hour BETWEEN 7 AND 9" if morning else ""
s = q("""
WITH dep AS (SELECT start_station_id AS station_id, count(*) AS n FROM trips WHERE {where}EXTRA GROUP BY 1),
     arr AS (SELECT end_station_id AS station_id, count(*) AS n FROM trips WHERE {where}EXTRA GROUP BY 1)
SELECT s.station_name, s.lat, s.lng, coalesce(dep.n, 0) AS departures, coalesce(arr.n, 0) AS arrivals,
       coalesce(arr.n, 0) - coalesce(dep.n, 0) AS net_flow
FROM stations s JOIN dep USING (station_id) LEFT JOIN arr USING (station_id)""".replace("EXTRA", extra))
lim = max(1, s["net_flow"].abs().quantile(0.95))
fig = go.Figure(go.Scattermap(
    lat=s["lat"], lon=s["lng"], mode="markers",
    marker=dict(size=6 + 24 * (s["departures"] + s["arrivals"]) / (s["departures"] + s["arrivals"]).max(),
                color=s["net_flow"].clip(-lim, lim), cmin=-lim, cmax=lim,
                colorscale=[[0, "#c42d2e"], [0.5, "#efefef"], [1, "#1757ac"]],
                colorbar=dict(title="Net bikes", thickness=10)),
    customdata=s[["station_name", "departures", "arrivals", "net_flow"]],
    hovertemplate="<b>%{customdata[0]}</b><br>Departures %{customdata[1]:,}<br>"
                  "Arrivals %{customdata[2]:,}<br>Net %{customdata[3]:+,}<extra></extra>"))
fig.update_layout(map=dict(style="carto-positron", center=dict(lat=s.lat.mean(), lon=s.lng.mean()), zoom=12.3),
                  height=520, margin=dict(l=0, r=0, t=0, b=0), font=FONT)
m1, m2 = st.columns([3, 2])
m1.plotly_chart(fig, width='stretch')
m2.markdown("**Biggest imbalances** — blue stations gain bikes, red stations lose them (trucks must refill).")
m2.dataframe(s.reindex(s["net_flow"].abs().sort_values(ascending=False).index).head(12)
             [["station_name", "departures", "arrivals", "net_flow"]],
             hide_index=True, width='stretch')

# ---- Busiest routes ----
st.subheader("Busiest routes")
r = q("""SELECT start_station_name AS "From", end_station_name AS "To", count(*) AS "Trips",
         round(median(duration_min), 1) AS "Median minutes"
         FROM trips WHERE {where} AND NOT round_trip GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 10""")
st.dataframe(r, hide_index=True, width='stretch')
st.caption("Source: Citi Bike System Data (Lyft), Jersey City & Hoboken. Trips under 1 minute, over 3 hours "
           "or without a station are excluded.")


# ---- Demand forecast (ML) ----
FC = ROOT / "data" / "processed" / "demand_forecast_test.parquet"
st.divider()
st.subheader("Day-ahead demand forecast (LightGBM + weather), 15–31 Oct 2024")
if not FC.exists():
    st.info("Run `python models.py` to train the forecast (needs the Jul–Sep history from scripts/download_data.py).")
else:
    import json
    import pandas as pd
    fc = pd.read_parquet(FC)
    mm = json.loads((ROOT / "results" / "model_metrics.json").read_text())
    names = ["All stations"] + sorted(fc.loc[fc.station != "ALL", "station_name"].dropna().unique())
    pick = st.selectbox("Station (20 busiest are modelled individually)", names)
    d = fc[fc.station == "ALL"] if pick == "All stations" else fc[fc.station_name == pick]
    key = "system_hourly" if pick == "All stations" else "top20_station_hourly"
    k = st.columns(4)
    wape = (d.trips - d.forecast).abs().sum() / d.trips.sum() * 100
    wape_b = (d.trips - d.lag_168).abs().sum() / d.trips.sum() * 100
    k[0].metric("Forecast WAPE (this view)", f"{wape:.1f}%")
    k[1].metric("Same-hour-last-week WAPE", f"{wape_b:.1f}%")
    k[2].metric("Model R² (test, all " + ("hours" if key == "system_hourly" else "20 stations") + ")",
                f"{mm[key]['model']['r2']:.3f}")
    k[3].metric("Rainy hours in test", int((d.drop_duplicates('ts').rain_mm > 0.2).sum()))
    fig = go.Figure()
    fig.add_scatter(x=d.ts, y=d.trips, name="Actual", line_color=BLUE)
    fig.add_scatter(x=d.ts, y=d.forecast, name="Forecast", line_color=ORANGE)
    fig.update_layout(title=f"Trips started per hour — {pick}")
    st.plotly_chart(style(fig, 360), width="stretch")
    st.caption("Trained on 1 Jul – 14 Oct 2024; settings chosen on 30 Sep – 14 Oct. Observed weather stands in "
               "for a day-ahead weather forecast. Single stations average a few trips an hour, so percentage "
               "errors are naturally larger there.")
