{# D06: the comparison key for e-mail addresses: trimmed and lower-cased. #}
{% macro normalise_email(col) -%}
    nullif(lower(trim({{ col }})), '')
{%- endmacro %}
