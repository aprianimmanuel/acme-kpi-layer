-- Bronze: the generator's campaigns table as written, one view over the parquet file.
select * from {{ source('bronze', 'campaigns') }}
