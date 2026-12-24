SELECT shipment_id,
       min(planned_departure_ts) AS planned_departure_ts, max(planned_arrival_ts) AS planned_arrival_ts,
       min(actual_departure_ts) AS actual_departure_ts, max(actual_arrival_ts) AS actual_arrival_ts,
       sum(distance_km) AS route_km, sum(delay_minutes) AS total_delay_minutes,
       sum(freight_cost_inr) AS freight_cost_inr, count(*) AS legs
FROM staging.stg_shipment_leg GROUP BY shipment_id
