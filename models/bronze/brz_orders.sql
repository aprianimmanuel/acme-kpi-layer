-- Bronze: the generator's orders table as written, one view over the parquet file.
select * from {{ source('bronze', 'orders') }}
