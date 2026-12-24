SELECT shipment_id, customer_id, commodity, wagon_type, origin_station_id, destination_station_id,
       tons, wagons, value_inr_per_ton, booked_ts, n_legs
FROM raw.shipment
