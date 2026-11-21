{#
  What counts as a sale: the one definition shared by every gold model that counts
  orders. metric_registry uses it for net_revenue, completed_orders,
  average_order_value and active_customers_30d; dim_customer for the customer-level
  KPIs (retention, repeat purchase, RFM). Completed orders only: refunded and
  cancelled orders are excluded (status is the order's final state), not subtracted.
  Change it here and every KPI that counts sales moves together.
#}
{% macro is_sale(status_col) -%}
    ({{ status_col }} = 'completed')
{%- endmacro %}
