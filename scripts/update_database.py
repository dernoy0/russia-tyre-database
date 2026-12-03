#!/usr/bin/env python3
"""Build and incrementally update a Russia-wide tyre-service database from OSM."""
from __future__ import annotations

import csv
import json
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
USER_AGENT = "RussiaTyreDatabase/1.1 (open-source OSM importer)"
FIELDS = [
    "osm_type", "osm_id", "name", "brand", "operator", "phone", "website",
    "opening_hours", "addr:country", "addr:region", "addr:city",
    "addr:street", "addr:housenumber", "addr:postcode", "latitude",
    "longitude", "tags", "osm_timestamp", "osm_url",
]

# Bounding box covering Russia. Small tiles avoid one enormous country-wide query.
SOUTH, NORTH = 41.0, 82.0
WEST, EAST = 19.0, 180.0
TILE_LAT, TILE_LON = 10.0, 10.0


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def build_query(since: datetime | None, bbox: tuple[float, float, float, float] | None = None) -> str:
    newer = f'(newer:"{iso(since)}")' if since else ""
    if bbox is None:
        scope = '(area["ISO3166-1"="RU"][admin_level=2];)'
        selectors = [
            f'nwr["shop"="tyres"]{newer}(area.ru);',
            f'nwr["service:vehicle:tyres"="yes"]{newer}(area.ru);',
            f'nwr["craft"="tyre_repair"]{newer}(area.ru);',
        ]
        prefix = '[out:json][timeout:180]; area["ISO3166-1"="RU"][admin_level=2]->.ru;'
    else:
        south, west, north, east = bbox
        box = f"({south},{west},{north},{east})"
        selectors = [
            f'nwr["shop"="tyres"]{newer}{box};',
            f'nwr["service:vehicle:tyres"="yes"]{newer}{box};',
            f'nwr["craft"="tyre_repair"]{newer}{box};',
        ]
        prefix = "[out:json][timeout:120];"
    return prefix + "\n(\n  " + "\n  ".join(selectors) + "\n);\nout center tags;"


def fetch_overpass(query: str) -> dict:
    body = urlencode({"data": query}).encode()
    errors = []
    for endpoint in OVERPASS_URLS:
        try:
            req = Request(endpoint, data=body, headers={
                "User-Agent": USER_AGENT,
                "Content-Type": "application/x-www-form-urlencoded",
            })
            with urlopen(req, timeout=150) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if "elements" not in payload:
                raise ValueError("Overpass response has no 'elements' field")
            return payload
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
            errors.append(f"{endpoint}: {exc}")
            time.sleep(4)
    raise RuntimeError("All Overpass endpoints failed: " + " | ".join(errors))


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


def save_csv(records: dict[tuple[str, str], dict]) -> None:
    temp_csv = CSV_PATH.with_suffix(".csv.tmp")
    with temp_csv.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        for key in sorted(records):
            writer.writerow(records[key])
    temp_csv.replace(CSV_PATH)


def load_state() -> dict:
    if not STATE_PATH.exists():
        return {}
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def write_state(state: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temp_state = STATE_PATH.with_suffix(".json.tmp")
    temp_state.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp_state.replace(STATE_PATH)


def fetch_tile_with_retry(query: str, label: str) -> dict:
    """Retry one tile a few times with growing pauses before giving up on it."""
    delays = [30, 60, 120]
    for attempt in range(len(delays) + 1):
        try:
            return fetch_overpass(query)
        except RuntimeError as exc:
            if attempt == len(delays):
                raise
            print(f"{label} failed (attempt {attempt + 1}): {exc}. Retrying in {delays[attempt]}s", flush=True)
            time.sleep(delays[attempt])
    raise RuntimeError("unreachable")


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    state = load_state()
    initial_done = bool(state.get("initial_import_completed"))
    previous = state.get("last_successful_sync")
    is_initial = not initial_done or not CSV_PATH.exists()
    since = None
    if not is_initial:
        previous_dt = datetime.fromisoformat(previous.replace("Z", "+00:00"))
        since = previous_dt - timedelta(hours=48)

    # Records are deduplicated by OSM type + ID, and completed tiles are stored
    # in state.json, so a failed import resumes from the first unfinished tile.
    records = load_existing()
    total_received = 0
    added_or_updated = 0
    osm_timestamps = []

    if is_initial:
        tiles = []
        lat = SOUTH
        while lat < NORTH:
            north = min(lat + TILE_LAT, NORTH)
            lon = WEST
            while lon < EAST:
                east = min(lon + TILE_LON, EAST)
                tiles.append((lat, lon, north, east))
                lon = east
            lat = north

        done = set(state.get("completed_tiles", []))
        print(f"Tiled full import: {len(tiles)} tiles, {len(done)} already done", flush=True)

        for index, bbox in enumerate(tiles, start=1):
            if index in done:
                continue
            try:
                payload = fetch_tile_with_retry(build_query(None, bbox), f"Tile {index}/{len(tiles)}")
            except RuntimeError as exc:
                write_state({**state, "completed_tiles": sorted(done), "initial_import_completed": False})
                print(f"Stopped at tile {index}/{len(tiles)}; progress saved, next run resumes here. {exc}", flush=True)
                return 1

            elements = payload.get("elements", [])
            total_received += len(elements)
            for element in elements:
                row = element_to_row(element)
                if row is None:
                    continue
                key = (str(row["osm_type"]), str(row["osm_id"]))
                records[key] = row
                added_or_updated += 1
            save_csv(records)
            done.add(index)
            timestamp = payload.get("osm3s", {}).get("timestamp_osm_base")
            if timestamp:
                osm_timestamps.append(timestamp)
            state = {**state, "completed_tiles": sorted(done), "initial_import_completed": False}
            write_state(state)
            print(
                f"Tile {index}/{len(tiles)} complete: {len(elements)} elements; "
                f"{len(records)} unique records saved",
                flush=True,
            )
            time.sleep(3)
    else:
        print(f"Starting incremental sync from {iso(since)}", flush=True)
        payload = fetch_tile_with_retry(build_query(since), "Incremental sync")
        elements = payload.get("elements", [])
        total_received = len(elements)
        for element in elements:
            row = element_to_row(element)
            if row is None:
                continue
            key = (str(row["osm_type"]), str(row["osm_id"]))
            records[key] = row
            added_or_updated += 1
        save_csv(records)
        osm_timestamps.append(payload.get("osm3s", {}).get("timestamp_osm_base", ""))

    completed = utc_now()
    new_state = {
        "last_successful_sync": iso(completed),
        "last_query_since": iso(since) if since else None,
        "initial_import_completed": True,
        "completed_tiles": [],
        "total_records": len(records),
        "last_run_received": total_received,
        "last_run_added_or_updated": added_or_updated,
        "source": "OpenStreetMap via Overpass API",
        "overpass_timestamp_osm_base": max(osm_timestamps) if osm_timestamps else None,
        "import_method": "10x10 degree tiles" if is_initial else "48-hour incremental sync",
    }
    write_state(new_state)

    print(f"Sync complete. Received {total_received} elements; database contains {len(records)} unique records.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
