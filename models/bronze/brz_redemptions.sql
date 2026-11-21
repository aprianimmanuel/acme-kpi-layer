-- Bronze: the generator's redemptions table as written, one view over the parquet file.
select * from {{ source('bronze', 'redemptions') }}
