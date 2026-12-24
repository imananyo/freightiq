SELECT CAST(segment_id AS INTEGER) AS segment_id, CAST(origin_station_id AS INTEGER) AS origin_station_id,
       CAST(destination_station_id AS INTEGER) AS destination_station_id, corridor,
       CAST(distance_km AS DECIMAL(8,2)) AS distance_km, avg_speed_kmph,
       CAST(base_transit_hours AS DECIMAL(6,2)) AS base_transit_hours,
       CAST(segment_capacity_tons_per_day AS DECIMAL(12,2)) AS segment_capacity_tons_per_day
FROM raw.route_segment
