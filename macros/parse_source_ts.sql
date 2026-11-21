{#
  D07: source timestamps arrive as text in four shapes.

    iso_utc                  2026-05-03T14:22:05Z   UTC, the export standard
    local_ymd_dash           2026-05-03 21:22:05    local time, no offset
    local_ymd_slash          2026/05/03 21:22:05    local time, no offset
    local_dmy_slash_minutes  03/05/2026 21:22       local time, no offset, no seconds

  Every offset-less shape is local time, var('source_local_offset_hours') ahead of
  UTC; parse_source_ts() subtracts it so all timestamps are naive UTC. The offset is
  re-estimated from the data by tests/defects/assert_d07_local_offset_matches_data.sql.
  Text that matches no shape gives format 'unparseable' and a null timestamp, so a
  not_null test fails loudly instead of a wrong time slipping through.
#}

{% macro source_ts_format(col) -%}
    case
        when {{ col }} is null then null
        when regexp_full_match({{ col }}, '\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z') then 'iso_utc'
        when regexp_full_match({{ col }}, '\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}') then 'local_ymd_dash'
        when regexp_full_match({{ col }}, '\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}') then 'local_ymd_slash'
        when regexp_full_match({{ col }}, '\d{2}/\d{2}/\d{4} \d{2}:\d{2}') then 'local_dmy_slash_minutes'
        else 'unparseable'
    end
{%- endmacro %}

{# The timestamp exactly as written (local shapes not shifted). #}
{% macro parse_source_ts_as_written(col) -%}
    case {{ source_ts_format(col) }}
        when 'iso_utc' then try_strptime({{ col }}, '%Y-%m-%dT%H:%M:%SZ')
        when 'local_ymd_dash' then try_strptime({{ col }}, '%Y-%m-%d %H:%M:%S')
        when 'local_ymd_slash' then try_strptime({{ col }}, '%Y/%m/%d %H:%M:%S')
        when 'local_dmy_slash_minutes' then try_strptime({{ col }}, '%d/%m/%Y %H:%M')
    end
{%- endmacro %}

{# True when the value was written in local time and has been shifted to UTC. #}
{% macro is_local_source_ts(col) -%}
    coalesce(starts_with({{ source_ts_format(col) }}, 'local_'), false)
{%- endmacro %}

{# The timestamp in UTC (naive TIMESTAMP). #}
{% macro parse_source_ts(col) -%}
    (
        {{ parse_source_ts_as_written(col) }}
        - case when {{ is_local_source_ts(col) }}
            then to_hours({{ var('source_local_offset_hours') }})
            else to_hours(0)
          end
    )
{%- endmacro %}
