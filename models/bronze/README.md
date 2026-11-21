Bronze: the 11 generator tables declared as dbt sources (`_sources.yml`, read in
place from `ACME_BRONZE_PATH`) and one `brz_<table>` view per source with no logic.
Silver models and unit tests read the `brz_` views.
