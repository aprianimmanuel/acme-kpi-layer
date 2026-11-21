{#
  accepted_range: fails for rows whose value is outside [min_value, max_value]
  (or the open interval when inclusive=false). Nulls pass; pair with not_null.
  Local equivalent of the dbt_utils test, so the project needs no package download.
#}
{% test accepted_range(model, column_name, min_value=none, max_value=none, inclusive=true) %}

select *
from {{ model }}
where {{ column_name }} is not null
  and (
      false
      {% if min_value is not none %}
      or {{ column_name }} {{ '<' if inclusive else '<=' }} {{ min_value }}
      {% endif %}
      {% if max_value is not none %}
      or {{ column_name }} {{ '>' if inclusive else '>=' }} {{ max_value }}
      {% endif %}
  )

{% endtest %}
