-- Bronze: the generator's events table as written, one view over the parquet file.
select * from {{ source('bronze', 'events') }}
