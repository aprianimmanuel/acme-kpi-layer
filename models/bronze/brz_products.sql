-- Bronze: the generator's products table as written, one view over the parquet file.
select * from {{ source('bronze', 'products') }}
