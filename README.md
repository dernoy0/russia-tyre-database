# Russia Tyre Database

An automatically updated directory of tyre shops and tyre-repair services in Russia, built from [OpenStreetMap](https://www.openstreetmap.org/) data through the [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API).

## Files

- `data/tyre_shops.csv` — current database, UTF-8 with BOM for spreadsheet compatibility.
- `data/tyre_shops.sqlite` — the same records as SQLite with indexes on city, region and phone, built by `scripts/csv_to_sqlite.py`.
- `data/state.json` — timestamp and statistics from the last successful sync.
- `scripts/csv_to_sqlite.py` — converts the CSV into the SQLite database.
- `scripts/update_database.py` — importer and incremental synchronizer.
- `.github/workflows/daily_scrape.yml` — daily GitHub Actions workflow.

## How it works

1. The first run requests all matching objects inside the OSM boundary for Russia.
2. Later runs request objects edited since the previous successful sync, with a 48-hour overlap.
3. Records are merged and deduplicated by `osm_type + osm_id`.
4. The CSV and sync state are written only after a successful Overpass response.
5. GitHub Actions commits changed data once per day.

The workflow runs at 06:00 UTC (09:00 Moscow time) and can also be started manually from the **Actions** tab.

## Included OSM tags

- `shop=tyres`
- `service:vehicle:tyres=yes`
- `craft=tyre_repair`

Coordinates for ways and relations use the Overpass `center` point. The CSV also includes common contact, address, opening-hours, and brand fields, plus the original tags as JSON.

## Limitations

- Coverage depends entirely on what contributors have mapped and tagged in OpenStreetMap; this is not a complete official register.
- A full-country first import can be large and may hit public Overpass rate limits or timeouts. The script retries several public instances, but a failed run does not update the sync timestamp.
- Incremental sync updates and adds objects. Objects deleted from OSM or retagged so they no longer match are not automatically removed from the CSV; periodic full reconciliation would be needed for that.
- Ways and relations are represented by their geometric center, not a guaranteed entrance or exact service location.
- The workflow depends on GitHub Actions availability and public Overpass services.

## Data licence and attribution

© OpenStreetMap contributors. The data is available under the [Open Database License (ODbL)](https://opendatacommons.org/licenses/odbl/). When using or redistributing this database, provide attribution to OpenStreetMap contributors and comply with the ODbL, including share-alike requirements where applicable. See [osm.org/copyright](https://www.openstreetmap.org/copyright).

This project is independent and is not affiliated with the OpenStreetMap Foundation.
