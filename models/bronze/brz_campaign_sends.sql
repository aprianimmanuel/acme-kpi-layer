-- Bronze: the generator's campaign_sends table as written, one view over the parquet file.
select * from {{ source('bronze', 'campaign_sends') }}
