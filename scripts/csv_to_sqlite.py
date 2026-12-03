#!/usr/bin/env python3
"""Load data/tyre_shops.csv into a SQLite database (data/tyre_shops.sqlite)."""
from __future__ import annotations

import csv
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "data" / "tyre_shops.csv"
DB_PATH = ROOT / "data" / "tyre_shops.sqlite"

SCHEMA = """
DROP TABLE IF EXISTS shops;
CREATE TABLE shops (
    osm_key TEXT PRIMARY KEY,
    osm_type TEXT NOT NULL,
    osm_id INTEGER NOT NULL,
    name TEXT,
    brand TEXT,
    operator TEXT,
    phone TEXT,
    website TEXT,
    opening_hours TEXT,
    country TEXT,
    region TEXT,
    city TEXT,
    street TEXT,
    housenumber TEXT,
    postcode TEXT,
    latitude REAL,
    longitude REAL,
    tags_json TEXT,
    osm_timestamp TEXT,
    osm_url TEXT
);
CREATE INDEX idx_shops_city ON shops(city);
CREATE INDEX idx_shops_region ON shops(region);
CREATE INDEX idx_shops_phone ON shops(phone);
"""


def clean(value):
    value = (value or "").strip()
    return value or None


def to_float(value):
    try:
        return float(value) if value else None
    except ValueError:
        return None


def main() -> int:
    if not CSV_PATH.exists():
        print(f"CSV not found: {CSV_PATH}. Run scripts/update_database.py first.", file=sys.stderr)
        return 1

    rows = 0
    with CSV_PATH.open(encoding="utf-8-sig", newline="") as src, sqlite3.connect(DB_PATH) as db:
        db.executescript(SCHEMA)
        for row in csv.DictReader(src):
            osm_type = clean(row.get("osm_type")) or ""
            osm_id = clean(row.get("osm_id"))
            if not osm_type or not osm_id:
                continue
            db.execute(
                "INSERT OR REPLACE INTO shops VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    f"{osm_type}:{osm_id}", osm_type, int(osm_id),
                    clean(row.get("name")), clean(row.get("brand")), clean(row.get("operator")),
                    clean(row.get("phone")), clean(row.get("website")), clean(row.get("opening_hours")),
                    clean(row.get("addr:country")), clean(row.get("addr:region")),
                    clean(row.get("addr:city")), clean(row.get("addr:street")),
                    clean(row.get("addr:housenumber")), clean(row.get("addr:postcode")),
                    to_float(row.get("latitude")), to_float(row.get("longitude")),
                    clean(row.get("tags")), clean(row.get("osm_timestamp")), clean(row.get("osm_url")),
                ),
            )
            rows += 1
    print(f"Loaded {rows} rows into {DB_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
