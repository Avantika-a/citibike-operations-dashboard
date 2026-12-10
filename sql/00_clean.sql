-- Clean trips and derive operational fields.
CREATE OR REPLACE TABLE raw AS
SELECT * FROM read_csv_auto('data/raw/*citibike-tripdata*.csv', union_by_name = true);

CREATE OR REPLACE TABLE trips AS
SELECT
    ride_id, rideable_type, member_casual,
    started_at, ended_at,
    date_diff('second', started_at, ended_at) / 60.0 AS duration_min,
    start_station_id, start_station_name, end_station_id, end_station_name,
    start_lat, start_lng, end_lat, end_lng,
    -- haversine distance in km (straight line, not the route ridden)
    2 * 6371 * asin(sqrt(
        pow(sin(radians(end_lat - start_lat) / 2), 2) +
        cos(radians(start_lat)) * cos(radians(end_lat)) * pow(sin(radians(end_lng - start_lng) / 2), 2)
    )) AS distance_km,
    start_station_id = end_station_id AS round_trip,
    hour(started_at) AS hour,
    isodow(started_at) >= 6 AS is_weekend,
    CAST(started_at AS DATE) AS day
FROM raw
WHERE date_diff('second', started_at, ended_at) BETWEEN 60 AND 3 * 3600   -- false starts and lost/unreturned bikes
  AND start_station_id IS NOT NULL AND end_station_id IS NOT NULL          -- dockless / missing end station
  -- monthly files include a few trips that started the previous evening; keep only the file's own month(s)
  AND date_trunc('month', started_at) IN (
      SELECT m FROM (SELECT date_trunc('month', started_at) AS m, count(*) AS c FROM raw GROUP BY 1)
      WHERE c > 0.01 * (SELECT count(*) FROM raw));

-- One row per station with its location (median of reported coordinates).
CREATE OR REPLACE TABLE stations AS
SELECT station_id, any_value(station_name) AS station_name, median(lat) AS lat, median(lng) AS lng
FROM (
    SELECT start_station_id AS station_id, start_station_name AS station_name, start_lat AS lat, start_lng AS lng FROM trips
    UNION ALL
    SELECT end_station_id, end_station_name, end_lat, end_lng FROM trips
)
GROUP BY station_id;
