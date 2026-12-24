SELECT f.segment_id, f.origin_code, f.destination_code, f.corridor, count(*) AS legs, sum(f.tons) AS tons,
       avg(CAST(f.is_delayed AS DOUBLE)) AS delay_rate, avg(f.delay_minutes) AS avg_delay_minutes,
       avg(f.congestion_index) AS avg_congestion
FROM marts.fct_shipment_leg f GROUP BY 1, 2, 3, 4
