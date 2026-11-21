-- Bronze: the generator's partners table as written, one view over the parquet file.
select * from {{ source('bronze', 'partners') }}
