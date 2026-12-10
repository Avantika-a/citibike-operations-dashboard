-- name: data_quality
SELECT
    (SELECT count(*) FROM raw) AS raw_trips,
    (SELECT count(*) FROM raw WHERE date_diff('second', started_at, ended_at) < 60) AS under_1_min,
    (SELECT count(*) FROM raw WHERE date_diff('second', started_at, ended_at) > 3 * 3600) AS over_3_hours,
    (SELECT count(*) FROM raw WHERE start_station_id IS NULL OR end_station_id IS NULL) AS missing_station,
    (SELECT count(*) FROM trips) AS clean_trips;

-- name: kpis
SELECT count(*) AS trips,
       count(DISTINCT start_station_id) AS active_stations,
       round(100.0 * count(*) FILTER (WHERE member_casual = 'member') / count(*), 1) AS member_pct,
       round(100.0 * count(*) FILTER (WHERE rideable_type = 'electric_bike') / count(*), 1) AS ebike_pct,
       round(median(duration_min), 1) AS median_minutes,
       round(median(distance_km) FILTER (WHERE NOT round_trip), 2) AS median_km,
       round(100.0 * count(*) FILTER (WHERE round_trip) / count(*), 1) AS round_trip_pct
FROM trips;

-- name: rider_profile
SELECT member_casual, count(*) AS trips,
       round(median(duration_min), 1) AS median_minutes,
       round(100.0 * count(*) FILTER (WHERE is_weekend) / count(*), 1) AS weekend_pct,
       round(100.0 * count(*) FILTER (WHERE rideable_type = 'electric_bike') / count(*), 1) AS ebike_pct,
       round(100.0 * count(*) FILTER (WHERE round_trip) / count(*), 1) AS round_trip_pct
FROM trips GROUP BY member_casual ORDER BY trips DESC;

-- name: hourly_demand
-- Average trips per day by hour, weekday vs weekend.
SELECT is_weekend, hour, member_casual,
       round(count(*) / any_value(d.n_days), 1) AS avg_trips_per_day
FROM trips JOIN (SELECT is_weekend, count(DISTINCT day) AS n_days FROM trips GROUP BY 1) d USING (is_weekend)
GROUP BY is_weekend, hour, member_casual ORDER BY is_weekend, member_casual, hour;

-- name: daily_trips
SELECT day, count(*) AS trips,
       count(*) FILTER (WHERE member_casual = 'member') AS member_trips,
       count(*) FILTER (WHERE member_casual = 'casual') AS casual_trips
FROM trips GROUP BY day ORDER BY day;

-- name: station_balance
-- Rebalancing need: stations that lose (or gain) bikes over the month.
WITH dep AS (SELECT start_station_id AS station_id, count(*) AS departures FROM trips GROUP BY 1),
     arr AS (SELECT end_station_id   AS station_id, count(*) AS arrivals   FROM trips GROUP BY 1)
SELECT s.station_id, s.station_name, s.lat, s.lng,
       coalesce(departures, 0) AS departures, coalesce(arrivals, 0) AS arrivals,
       coalesce(arrivals, 0) - coalesce(departures, 0) AS net_flow,
       coalesce(departures, 0) + coalesce(arrivals, 0) AS total_activity
FROM stations s LEFT JOIN dep USING (station_id) LEFT JOIN arr USING (station_id)
ORDER BY total_activity DESC;

-- name: morning_imbalance
-- Weekday 7-10am: where do bikes drain from and pile up? (the truck schedule question)
WITH dep AS (SELECT start_station_id AS station_id, count(*) AS n FROM trips
             WHERE NOT is_weekend AND hour BETWEEN 7 AND 9 GROUP BY 1),
     arr AS (SELECT end_station_id AS station_id, count(*) AS n FROM trips
             WHERE NOT is_weekend AND hour(ended_at) BETWEEN 7 AND 9 GROUP BY 1)
SELECT s.station_name,
       round((coalesce(arr.n, 0) - coalesce(dep.n, 0)) / (SELECT count(DISTINCT day) FROM trips WHERE NOT is_weekend), 1) AS avg_net_bikes_per_weekday_morning
FROM stations s LEFT JOIN dep USING (station_id) LEFT JOIN arr USING (station_id)
ORDER BY abs(coalesce(arr.n, 0) - coalesce(dep.n, 0)) DESC
LIMIT 12;

-- name: top_routes
SELECT start_station_name, end_station_name, count(*) AS trips,
       round(median(duration_min), 1) AS median_minutes
FROM trips WHERE NOT round_trip
GROUP BY ALL ORDER BY trips DESC LIMIT 10;

-- name: duration_distribution
SELECT member_casual, least(floor(duration_min / 5) * 5, 60)::INT AS minutes_bucket, count(*) AS trips
FROM trips GROUP BY ALL ORDER BY member_casual, minutes_bucket;
