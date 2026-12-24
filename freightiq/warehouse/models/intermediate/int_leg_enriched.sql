SELECT l.*, s.corridor,
       o.station_code AS origin_code, o.region AS origin_region,
       d.station_code AS destination_code, d.region AS destination_region,
       CAST(l.actual_departure_ts AS DATE) AS departure_date,
       hour(l.actual_departure_ts) AS departure_hour,
       dayofweek(l.actual_departure_ts) AS departure_dow,
       month(l.actual_departure_ts) AS departure_month
FROM staging.stg_shipment_leg l
JOIN staging.stg_route_segment s USING (segment_id)
JOIN staging.stg_station o ON o.station_id = l.origin_station_id
JOIN staging.stg_station d ON d.station_id = l.destination_station_id
