SELECT CAST(station_id AS INTEGER) AS station_id, upper(trim(station_code)) AS station_code,
       station_name, CAST(latitude AS DECIMAL(9,6)) AS latitude, CAST(longitude AS DECIMAL(9,6)) AS longitude,
       region, CAST(max_daily_capacity_tons AS DECIMAL(12,2)) AS max_daily_capacity_tons, role
FROM raw.station
