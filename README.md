# Citi Bike Operations Dashboard

An interactive operations dashboard built from **118,307 real Citi Bike trip records** (Jersey City & Hoboken, October 2024). It answers the questions an operations team asks every day: when is demand highest, who is riding, and which stations need bikes moved in or out.

![Dashboard](images/dashboard_top.jpg)
![Station map](images/dashboard_map.jpg)

## Features

- **Filters** for date range, rider type (member / casual) and bike type (classic / electric), applied to every view
- **KPI tiles:** trips, trips per day, member share, e-bike share, median trip time and distance
- **Demand:** daily trips by rider type, and average trips by hour (weekday vs weekend)
- **Rebalancing map:** every station sized by activity and coloured by net flow (blue fills up, red empties), with a "weekday mornings only" toggle
- **Busiest routes** table

The dashboard queries a Parquet file with DuckDB on every interaction, so filters stay fast without loading everything into pandas.

## Key findings (October 2024)

- **117,901 clean trips, ~3,800 a day.** Members take **75.9%** of trips; **58.9%** are on e-bikes. The median trip is just **6.2 minutes** and 1.1 km — mostly short hops to transit.
- **Two different customers:** members ride commuter-shaped peaks (8am and 5–6pm on weekdays) and take only 21% of their trips at weekends. Casual riders take 35% of trips at weekends, ride longer (7.8 vs 5.8 min median) and prefer e-bikes (71%).
- **Transit hubs drive rebalancing.** On an average weekday morning **Grove St PATH and Hoboken Terminal each gain ~80 more bikes than they lose** between 7 and 10am, as riders bike to the train. Residential stations such as Hamilton Park, Brunswick St and Liberty Light Rail drain by ~13 bikes each. Trucks need to move bikes from the hubs back to the neighbourhoods before the evening return wave.
- **The busiest route** is Hoboken Terminal (Hudson St) → Hoboken Ave at Monmouth St (655 trips); five of the top ten routes start or end at Grove St PATH.

![Morning imbalance](images/morning_imbalance.png)
![Hourly demand](images/hourly_demand.png)

## Data cleaning

| Rule | Trips flagged |
|---|---|
| Shorter than 1 minute (false starts) | 0 in this file |
| Longer than 3 hours (lost or unreturned bikes) | 158 |
| Missing start or end station | 292 |
| Started in the previous month (file overlap) | 9 |
| **Clean trips** | **117,901** of 118,307 (some trips fail more than one rule) |

A few trips end at Manhattan stations; those stations appear as destinations only and are left out of the station map.

## Demand forecasting (`models.py`)

This section forecasts bikes taken per hour **one day ahead**, both for the whole system and for each of the 20 busiest stations. Rebalancing crews plan against exactly these numbers.

- **Data.** July–October 2024 trips (the extra months sit in `data/raw/history/` so the October dashboard numbers do not change), joined to hourly observed weather from [Open-Meteo](https://open-meteo.com/).
- **Split.** The model trains on 1 Jul – 14 Oct. Hyper-parameters (a 6-setting grid × 3 tree counts) and the final form are chosen on 30 Sep – 14 Oct. The test set is **15–31 Oct**, never touched before the final run.
- **Features.** Hour, weekday, holiday, temperature, rain (now and over the last 3 h), wind, humidity, and demand lags of 24 h, 48 h, 168 h and 336 h. All of these are known a day ahead, if weather comes from a forecast.

| Target | Model | R² | WAPE | Same hour last week (WAPE) | 2-week same-hour mean (WAPE) |
|---|---|---|---|---|---|
| System, trips / hour | LightGBM + 2-week mean blend (picked on validation) | **0.961** | **11.0%** | 13.1% | 11.3% |
| 20 busiest stations, trips / hour | LightGBM | **0.766** | **44.8%** | 55.8% | 49.2% |

- **Station-level percentages are large by nature.** A single station averages only a few trips an hour, so ±1 bike is a big percentage. R² and the 20% error cut against last week are the fairer reading.
- **Weather barely mattered in this test window.** Only one hour of 15–31 October had measurable rain, so the no-weather ablation scores almost the same. A wetter month would show the weather features' value.
- **Caveat.** The weather used is *observed*, standing in for a day-ahead weather forecast. With forecast errors, accuracy would be slightly lower.

![Forecast](images/demand_forecast.png)

The dashboard has a forecast section at the bottom: pick "All stations" or any of the 20 modelled stations to see forecast vs actual.

![Forecast in dashboard](images/dashboard_forecast.jpg)

## Run it

```bash
pip install -r requirements.txt
python scripts/download_data.py      # Oct 2024 + Jul-Sep history + weather (~25 MB of zips)
python prepare.py                    # clean, run SQL, write results/ and images/
python models.py                     # demand forecast (needs the Jul-Sep history + weather)
streamlit run app.py
```

Other months: `python scripts/download_data.py JC-202409` (any month listed in the [Citi Bike S3 bucket](https://s3.amazonaws.com/tripdata/index.html)).

```
sql/00_clean.sql     cleaning, haversine distance, station table
sql/queries.sql      KPIs, rider profile, hourly demand, station balance, morning imbalance, routes
prepare.py           runs the SQL, saves results/*.csv, charts and data/processed/*.parquet
app.py               Streamlit + Plotly dashboard
```

## Data

[Citi Bike System Data](https://citibikenyc.com/system-data), provided by Lyft under the NYCBS Data Use Policy. Raw and processed files are not committed.

**Tools:** DuckDB SQL, Python, LightGBM, Open-Meteo API, Streamlit, Plotly, pandas, matplotlib
