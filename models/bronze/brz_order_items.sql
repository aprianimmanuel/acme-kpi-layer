-- Bronze: the generator's order_items table as written, one view over the parquet file.
select * from {{ source('bronze', 'order_items') }}
