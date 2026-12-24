-- Central fact table at shipment-leg grain.
SELECT leg_id, shipment_id, leg_seq, segment_id, origin_station_id, destination_station_id,
       departure_date AS date_key, commodity, wagon_type, corridor, origin_code, destination_code,
       origin_region, destination_region, tons, wagons, distance_km, base_transit_hours,
       planned_departure_ts, planned_arrival_ts, actual_departure_ts, actual_arrival_ts,
       actual_transit_hours, weather_severity, congestion_index, delay_minutes, is_delayed,
       freight_cost_inr, departure_hour, departure_dow, departure_month
FROM intermediate.int_leg_enriched
