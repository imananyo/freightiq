SELECT booked_date AS date_key, commodity, count(*) AS shipments, sum(tons) AS tons
FROM marts.fct_shipment GROUP BY 1, 2
