{#
  D12: amounts arrive as text. Most look like 1234.56; one partner's export uses
  thousands separators, 1,234.56. Only a well-formed amount is cast: either plain
  digits or correctly grouped thousands (groups of three), with optional sign and
  decimals. Anything else (e.g. 1.234,56 or 12,34.00) becomes null, so not_null
  fails instead of a wrong number reaching revenue.
#}

{% macro has_thousands_separator(col) -%}
    coalesce(regexp_full_match(trim({{ col }}), '-?\d{1,3}(,\d{3})+(\.\d+)?'), false)
{%- endmacro %}

{% macro parse_amount(col, precision=14, scale=2) -%}
    case
        when regexp_full_match(trim({{ col }}), '-?\d+(\.\d+)?')
            then cast(trim({{ col }}) as decimal({{ precision }}, {{ scale }}))
        when {{ has_thousands_separator(col) }}
            then cast(replace(trim({{ col }}), ',', '') as decimal({{ precision }}, {{ scale }}))
    end
{%- endmacro %}
