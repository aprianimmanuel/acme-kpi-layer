-- Bronze: the generator's rewards table as written, one view over the parquet file.
select * from {{ source('bronze', 'rewards') }}
