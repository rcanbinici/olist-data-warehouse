# ADR-0002: Bronze layer

Date: 2026-12-28 · Status: accepted

## Context
The source is one historical snapshot of nine CSV files. The bronze layer has to keep it exactly as it is, load into both
DuckDB and BigQuery, and give the same result however often a load runs. BigQuery gets its data through load jobs from
local files, which cannot read partition values from folder names. The warehouse should also show changes over time,
which a single snapshot does not have.

## Decision
- **Strings only.** Every source column is loaded as a string and empty fields become null. Staging does the casts and
  the renames, including the misspelled `lenght` columns.
- **Metadata inside the files.** `_load_date` and `_source_file` are columns of the Parquet files, although the load date
  is also in the folder name. A BigQuery load job from a local file sees only the columns.
- **One marker per partition.** `_SUCCESS.json` records the source file, its SHA-256, the row count and the columns. The
  same checksum and columns mean "up to date"; anything else fails unless `--replace` is given. A partition is written in
  a temporary folder, marker last, and then renamed into place.
- **Real and synthetic data never overwrite each other.** `--replace` works only if the marker names the same source
  file. A partition without a marker has an unknown origin, so it has to be removed by hand.
- **Checks first.** The checksum, the columns and the field count of every row are checked for all files before the first
  write. Polars fills short rows with nulls without an error, so the field counts are checked with the `csv` module.
- **Fixed, historical load dates.** The last order was placed on 2018-10-17, so the snapshot is loaded as 2018-10-18 and
  the day-2 sellers as 2018-10-25. Airflow will backfill these dates instead of loading the same snapshot every day.
- **A synthetic day 2.** `make-day2` writes the full sellers list again: 5% of the sellers move to the location of a real
  seller in a different city, and 30 new sellers are added. The file name, and so `_source_file`, says SYNTHETIC. Every
  choice is a ranking by SHA-256 of the seed and the seller ID, so a seed gives the same bytes on every machine and
  version. The day-2 load date must be after the latest load of the real sellers.
- **No geolocation.** No planned model uses the file, and it is the largest of the nine.

## Consequences
- A wrong value in the source shows up in staging, where the cast is, and not during ingestion.
- Reading bronze with Hive partitioning turned on adds a `load_date` column that repeats `_load_date`.
- A killed process can leave a `.load-*` folder behind. The next `ingest` stops and says how to restore or remove it; it
  never deletes the folder itself, because it can hold the only copy of a partition.
- "Different city" compares names without case, accents and extra spaces. Other spellings of a city count as different.

## Rejected alternatives
- Typed bronze: a type inference mistake, such as a zip code without its leading zero, would lose source data.
- An `_ingested_at` timestamp: every rerun would produce different data.
- Always overwriting: a changed source file would replace the loaded data without anyone noticing.
- Today's date as the load date: the same snapshot would become a new partition every day.
- pandera: comparing column names and field counts does not need a dependency.
- Deletions in day 2: a missing seller could mean a deletion or an incomplete file, and no model needs the case.
