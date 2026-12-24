SELECT d::DATE AS date_key, year(d) AS year, month(d) AS month, quarter(d) AS quarter,
       dayofweek(d) AS dow, strftime(d, '%Y-%m') AS year_month,
       CASE WHEN month(d) BETWEEN 6 AND 9 THEN TRUE ELSE FALSE END AS is_monsoon
FROM (SELECT unnest(generate_series((SELECT min(weather_date) FROM staging.stg_weather_daily)::TIMESTAMP,
                                    (SELECT max(weather_date) FROM staging.stg_weather_daily)::TIMESTAMP + INTERVAL 30 DAY,
                                    INTERVAL 1 DAY)) AS d)
