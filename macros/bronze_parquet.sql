{# Relation expression for one bronze parquet file, e.g. {{ bronze_parquet('customers') }}. #}
{% macro bronze_parquet(table_name) -%}
    read_parquet('{{ var("bronze_path") }}/{{ table_name }}.parquet')
{%- endmacro %}
