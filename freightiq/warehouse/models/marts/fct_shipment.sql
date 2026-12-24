SELECT s.*, t.planned_departure_ts, t.planned_arrival_ts, t.actual_departure_ts, t.actual_arrival_ts,
       t.route_km, t.total_delay_minutes, t.freight_cost_inr,
       date_diff('minute', t.planned_arrival_ts, t.actual_arrival_ts) / 60.0 AS arrival_variance_hours,
       -- on time = within 3h + 10% of planned door-to-door time
       date_diff('minute', t.planned_arrival_ts, t.actual_arrival_ts)
         <= 180 + 0.10 * date_diff('minute', t.planned_departure_ts, t.planned_arrival_ts) AS on_time,
       CAST(s.booked_ts AS DATE) AS booked_date
FROM staging.stg_shipment s JOIN intermediate.int_shipment_transit t USING (shipment_id)
