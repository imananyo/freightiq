SELECT strftime(booked_date, '%Y-%m') AS year_month, count(DISTINCT booked_date) AS days_covered,
       count(*) AS shipments, sum(tons) AS tons,
       avg(CAST(on_time AS DOUBLE)) AS on_time_rate, avg(total_delay_minutes) AS avg_delay_minutes,
       sum(freight_cost_inr) AS freight_cost_inr
FROM marts.fct_shipment GROUP BY 1 ORDER BY 1
