#!/usr/bin/env python3
"""Build and incrementally update a Russia-wide tyre-service database from OSM."""
from __future__ import annotations

import csv
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
CSV_PATH = DATA_DIR / "tyre_shops.csv"
STATE_PATH = DATA_DIR / "state.json"
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
USER_AGENT = "RussiaTyreDatabase/1.0 (open-source OSM data importer)"
FIELDS = [
    "osm_type", "osm_id", "name", "brand", "operator", "phone", "website",
    "opening_hours", "addr:country", "addr:region", "addr:city",
    "addr:street", "addr:housenumber", "addr:postcode", "latitude",
    "longitude", "tags", "osm_timestamp", "osm_url",
]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def build_query(since: datetime | None) -> str:
    newer = f'(newer:"{iso(since)}")' if since else ""
    return f"""[out:json][timeout:180];
area["ISO3166-1"="RU"][admin_level=2]->.ru;
(
  nwr["shop"="tyres"]{newer}(area.ru);
  nwr["service:vehicle:tyres"="yes"]{newer}(area.ru);
  nwr["craft"="tyre_repair"]{newer}(area.ru);
);
out center tags;"""


def fetch_overpass(query: str) -> dict:
    body = urlencode({"data": query}).encode()
    errors = []
    for endpoint in OVERPASS_URLS:
        for attempt in range(2):
            try:
                req = Request(endpoint, data=body, headers={
                    "User-Agent": USER_AGENT,
                    "Content-Type": "application/x-www-form-urlencoded",
                })
                with urlopen(req, timeout=240) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                if "elements" not in payload:
                    raise ValueError("Overpass response has no 'elements' field")
                return payload
            except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
                errors.append(f"{endpoint} (attempt {attempt + 1}): {exc}")
                time.sleep(3 * (attempt + 1))
    raise RuntimeError("All Overpass endpoints failed:\n" + "\n".join(errors))


def element_to_row(element: dict) -> dict | None:
    tags = element.get("tags", {})
    if element.get("type") == "node":
        lat, lon = element.get("lat"), element.get("lon")
    else:
        center = element.get("center") or {}
        lat, lon = center.get("lat"), center.get("lon")
    if lat is None or lon is None:
        return None

    row = {field: "" for field in FIELDS}
    row.update({
        "osm_type": element.get("type", ""),
        "osm_id": element.get("id", ""),
        "latitude": lat,
        "longitude": lon,
        "tags": json.dumps(tags, ensure_ascii=False, sort_keys=True),
        "osm_timestamp": element.get("timestamp", ""),
        "osm_url": f'https://www.openstreetmap.org/{element.get("type")}/{element.get("id")}',
    })
    for key in (
        "name", "brand", "operator", "phone", "website", "opening_hours",
        "addr:country", "addr:region", "addr:city", "addr:street",
        "addr:housenumber", "addr:postcode",
    ):
        row[key] = tags.get(key, "")
    return row


def load_existing() -> dict[tuple[str, str], dict]:
    if not CSV_PATH.exists():
        return {}
    with CSV_PATH.open("r", encoding="utf-8-sig", newline="") as file:
        return {
            (row["osm_type"], row["osm_id"]): row
            for row in csv.DictReader(file)
            if row.get("osm_type") and row.get("osm_id")
        }


def load_state() -> dict:
    if not STATE_PATH.exists():
        return {}
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    state = load_state()
    previous = state.get("last_successful_sync")
    is_initial = not previous or not CSV_PATH.exists()

    # Re-fetch a 48-hour overlap to catch delayed edits and transient API gaps.
    since = None
    if not is_initial:
        previous_dt = datetime.fromisoformat(previous.replace("Z", "+00:00"))
        since = previous_dt - timedelta(hours=48)

    print("Starting full import" if is_initial else f"Incremental sync from {iso(since)}")
    payload = fetch_overpass(build_query(since))
    elements = payload.get("elements", [])
    records = load_existing() if not is_initial else {}

    added_or_updated = 0
    for element in elements:
        row = element_to_row(element)
        if row is None:
            continue
        key = (str(row["osm_type"]), str(row["osm_id"]))
        records[key] = row
        added_or_updated += 1

    temp_csv = CSV_PATH.with_suffix(".csv.tmp")
    with temp_csv.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        for key in sorted(records):
            writer.writerow(records[key])
    temp_csv.replace(CSV_PATH)

    completed = utc_now()
    new_state = {
        "last_successful_sync": iso(completed),
        "last_query_since": iso(since) if since else None,
        "initial_import_completed": True,
        "total_records": len(records),
        "last_run_received": len(elements),
        "last_run_added_or_updated": added_or_updated,
        "source": "OpenStreetMap via Overpass API",
        "overpass_timestamp_osm_base": payload.get("osm3s", {}).get("timestamp_osm_base"),
    }
    temp_state = STATE_PATH.with_suffix(".json.tmp")
    temp_state.write_text(json.dumps(new_state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp_state.replace(STATE_PATH)

    print(f"Received {len(elements)} OSM elements; database now contains {len(records)} records.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
