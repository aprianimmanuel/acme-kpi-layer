-- Bronze: the generator's points_ledger table as written, one view over the parquet file.
select * from {{ source('bronze', 'points_ledger') }}
