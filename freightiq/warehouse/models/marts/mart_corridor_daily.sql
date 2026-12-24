SELECT date_key, corridor, count(*) AS legs, sum(tons) AS tons,
       avg(CAST(is_delayed AS DOUBLE)) AS delay_rate, avg(delay_minutes) AS avg_delay_minutes,
       avg(congestion_index) AS avg_congestion, avg(weather_severity) AS avg_weather
FROM marts.fct_shipment_leg GROUP BY 1, 2
