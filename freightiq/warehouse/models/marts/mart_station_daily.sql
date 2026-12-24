SELECT date_key, origin_station_id AS station_id, origin_code AS station_code, count(*) AS departures,
       sum(tons) AS tons, avg(congestion_index) AS avg_congestion, avg(CAST(is_delayed AS DOUBLE)) AS delay_rate
FROM marts.fct_shipment_leg GROUP BY 1, 2, 3
