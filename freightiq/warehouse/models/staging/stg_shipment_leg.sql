SELECT leg_id, shipment_id, leg_seq, segment_id, origin_station_id, destination_station_id,
       commodity, wagon_type, tons, wagons, distance_km, base_transit_hours,
       planned_departure_ts, planned_arrival_ts, actual_departure_ts, actual_arrival_ts,
       actual_transit_hours, weather_severity, congestion_index,
       delay_minutes, is_delayed, freight_cost_inr
FROM raw.shipment_leg
WHERE tons > 0 AND actual_arrival_ts >= actual_departure_ts
