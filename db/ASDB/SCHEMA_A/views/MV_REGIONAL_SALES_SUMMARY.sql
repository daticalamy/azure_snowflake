create or replace materialized view MV_REGIONAL_SALES_SUMMARY(
	REGION,
	SALES_MONTH,
	ORDER_COUNT,
	TOTAL_UNITS_SOLD,
	GROSS_REVENUE,
	AVG_UNIT_PRICE
) as
SELECT
    region,
    DATE_TRUNC('MONTH', order_date)     AS sales_month,
    COUNT(*)                            AS order_count,
    SUM(quantity)                       AS total_units_sold,
    SUM(quantity * unit_price)          AS gross_revenue,
    AVG(unit_price)                     AS avg_unit_price
FROM SALES_ORDERS
WHERE status = 'COMPLETE'
GROUP BY region, DATE_TRUNC('MONTH', order_date);
