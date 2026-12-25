#!/usr/bin/env python3
"""Inspect comma-separated music CSV exports without changing any files."""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable

EXPECTED_COLUMNS = [
    "Artist", "Track", "Album", "Album_type", "Danceability", "Energy",
    "Loudness", "Speechiness", "Acousticness", "Instrumentalness", "Liveness",
    "Valence", "Tempo", "Duration_min", "Title", "Channel", "Views", "Likes",
    "Comments", "Licensed", "official_video", "Stream", "EnergyLiveness",
    "most_playedon",
]
EXTRA_FIELDS_KEY = "__extra_fields__"

TEXT_COLUMNS = {
    "Artist", "Track", "Album", "Album_type", "Title", "Channel", "most_playedon"
}
DECIMAL_COLUMNS = {
    "Danceability", "Energy", "Loudness", "Speechiness", "Acousticness",
    "Instrumentalness", "Liveness", "Valence", "Tempo", "Duration_min",
    "EnergyLiveness",
}
INTEGER_COLUMNS = {"Views", "Likes", "Comments", "Stream"}
BOOLEAN_COLUMNS = {"Licensed", "official_video"}
BOOLEAN_TOKENS = {"true", "false", "t", "f", "yes", "no", "y", "n", "1", "0"}


def classify(value: str | None) -> str:
    """Return a lexical type; semantic TEXT columns are still stored as TEXT."""
    if value is None or not value.strip():
        return "empty"
    text = value.strip()
    if text.casefold() in BOOLEAN_TOKENS:
        return "boolean_like"
    try:
        number = Decimal(text)
    except InvalidOperation:
        return "text"
    if not number.is_finite():
        return "invalid_number"
    return "integer" if number == number.to_integral_value() else "decimal"


def is_decimal(value: str) -> bool:
    try:
        number = Decimal(value.strip().replace(",", ""))
    except InvalidOperation:
        return False
    return number.is_finite()


def is_integer(value: str) -> bool:
    if not is_decimal(value):
        return False
    return Decimal(value.strip().replace(",", "")).to_integral_value() == Decimal(
        value.strip().replace(",", "")
    )


def is_boolean(value: str) -> bool:
    return value.strip().casefold() in BOOLEAN_TOKENS


def expand_paths(paths: Iterable[Path]) -> list[Path]:
    found: list[Path] = []
    for path in paths:
        if path.is_dir():
            found.extend(sorted(path.glob("*.csv")))
        elif path.exists() and path.is_file():
            found.append(path)
        else:
            print(f"WARNING: not found: {path}")
    return list(dict.fromkeys(found))


def print_file_report(path: Path, example_limit: int = 8) -> None:
    """Use the standard comma CSV dialect; do not let Sniffer reinterpret rows."""
    counts: Counter[str] = Counter()
    types: dict[str, Counter[str]] = {}
    invalid_counts: Counter[str] = Counter()
    invalid_examples: dict[str, str] = {}
    track_artist_counts: Counter[tuple[str, str]] = Counter()
    full_track_counts: Counter[tuple[str, str, str]] = Counter()
    album_type_values: dict[tuple[str, str], set[str]] = {}
    malformed_examples: list[dict[str, object]] = []
    row_count = 0
    extra_rows = 0
    short_rows = 0

    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(
            handle,
            dialect="excel",
            restkey=EXTRA_FIELDS_KEY,
            restval=None,
            strict=True,
        )
        headers = reader.fieldnames or []
        if not headers:
            raise ValueError(f"{path}: no header row found")
        if len(headers) != len(set(headers)):
            raise ValueError(f"{path}: duplicate column names in header")

        types = {name: Counter() for name in headers}
        for record_number, row in enumerate(reader, start=1):
            row_count = record_number
            extra = row.pop(EXTRA_FIELDS_KEY, None)
            missing_values = [name for name in headers if row.get(name) is None]
            if extra is not None:
                extra_rows += 1
            if missing_values:
                short_rows += 1
            if (extra is not None or missing_values) and len(malformed_examples) < example_limit:
                malformed_examples.append({
                    "record": record_number,
                    "extra_field_count": len(extra or []),
                    "missing_columns": missing_values,
                })

            for name in headers:
                value = row.get(name)
                if value is None or not value.strip():
                    counts[name] += 1
                types[name][classify(value)] += 1

            # Validate semantic types, not inferred lexical types. Title/Channel remain TEXT.
            for name in DECIMAL_COLUMNS:
                value = row.get(name)
                if value is not None and value.strip() and not is_decimal(value):
                    invalid_counts[name] += 1
                    invalid_examples.setdefault(name, value)
            for name in INTEGER_COLUMNS:
                value = row.get(name)
                if value is not None and value.strip() and not is_integer(value):
                    invalid_counts[name] += 1
                    invalid_examples.setdefault(name, value)
            for name in BOOLEAN_COLUMNS:
                value = row.get(name)
                if value is not None and value.strip() and not is_boolean(value):
                    invalid_counts[name] += 1
                    invalid_examples.setdefault(name, value)

            artist = (row.get("Artist") or "").strip()
            track = (row.get("Track") or "").strip()
            album = (row.get("Album") or "").strip()
            if artist and track:
                track_artist_counts[(artist, track)] += 1
            if artist and album and track:
                full_track_counts[(artist, album, track)] += 1
            album_type = (row.get("Album_type") or "").strip()
            if artist and album and album_type:
                album_type_values.setdefault((artist, album), set()).add(album_type)

    missing_columns = set(EXPECTED_COLUMNS) - set(headers)
    extra_columns = set(headers) - set(EXPECTED_COLUMNS)

    duplicate_artist_track_rows = sum(n - 1 for n in track_artist_counts.values() if n > 1)
    duplicate_full_track_rows = sum(n - 1 for n in full_track_counts.values() if n > 1)
    conflicting_album_type_keys = {
        key: sorted(values) for key, values in album_type_values.items() if len(values) > 1
    }

    print(f"\nFILE: {path}")
    print("========== CSV STRUCTURE ==========")
    print(f"Records: {row_count:,}")
    print(f"Columns: {len(headers)}")
    print(f"Rows with extra fields: {extra_rows:,}")
    print(f"Rows with missing fields: {short_rows:,}")
    if missing_columns:
        print(f"Missing expected columns: {', '.join(sorted(missing_columns))}")
    if extra_columns:
        print(f"Additional columns: {', '.join(sorted(extra_columns))}")

    print("\n========== COLUMN INFORMATION ==========")
    for name in headers:
        observed = dict(types[name])
        print({"column": name, "types": observed, "missing": counts[name]})

    print("\n========== DUPLICATE CHECK ==========")
    print({
        "Artist+Track duplicate rows after first": duplicate_artist_track_rows,
        "Artist+Album+Track duplicate rows after first": duplicate_full_track_rows,
        "Artist+Album keys with conflicting Album_type": len(conflicting_album_type_keys),
    })
    if conflicting_album_type_keys:
        print("First album type conflicts:", list(conflicting_album_type_keys.items())[:example_limit])

    print("\n========== INVALID SEMANTIC VALUES ==========")
    print(dict(invalid_counts))
    if invalid_examples:
        print("First invalid examples:", invalid_examples)

    print("\n========== MALFORMED ROW EXAMPLES ==========")
    print(malformed_examples)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "paths", nargs="*", type=Path, default=[Path("data")],
        help="CSV files or directories to inspect (default: data/)",
    )
    args = parser.parse_args()
    files = expand_paths(args.paths)
    if not files:
        print("No CSV files found. Put your licensed source CSV in data/ and rerun.")
        return 0

    for path in files:
        try:
            print_file_report(path)
        except (OSError, UnicodeError, csv.Error, ValueError) as exc:
            print(f"ERROR inspecting {path}: {exc}")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
