-- Bronze: the generator's customers table as written, one view over the parquet file.
select * from {{ source('bronze', 'customers') }}
