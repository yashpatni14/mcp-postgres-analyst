#!/usr/bin/env python3
"""Load comma-separated Spotify/YouTube CSV exports into the normalized schema."""

from __future__ import annotations

import argparse
import csv
import os
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import psycopg

EXPECTED_COLUMNS = {
    "Artist", "Track", "Album", "Album_type", "Danceability", "Energy",
    "Loudness", "Speechiness", "Acousticness", "Instrumentalness", "Liveness",
    "Valence", "Tempo", "Duration_min", "Title", "Channel", "Views", "Likes",
    "Comments", "Licensed", "official_video", "Stream", "EnergyLiveness",
    "most_playedon",
}
EXTRA_FIELDS_KEY = "__extra_fields__"
TRACK_NUMERIC_COLUMNS = (
    "danceability", "energy", "loudness", "speechiness", "acousticness",
    "instrumentalness", "liveness", "valence", "tempo", "duration_min",
    "energy_liveness",
)
REQUIRED_TRACK_DECIMALS = set(TRACK_NUMERIC_COLUMNS) - {"energy_liveness"}


def clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value if value else None


def parse_decimal(value: str | None, field: str, row_number: int) -> Decimal | None:
    text = clean(value)
    if text is None:
        return None
    try:
        number = Decimal(text.replace(",", ""))
    except InvalidOperation as exc:
        raise ValueError(f"row {row_number}: {field} is not numeric: {text!r}") from exc
    if not number.is_finite():
        raise ValueError(f"row {row_number}: {field} must be a finite number")
    return number


def parse_required_decimal(value: str | None, field: str, row_number: int) -> Decimal:
    number = parse_decimal(value, field, row_number)
    if number is None:
        raise ValueError(f"row {row_number}: {field} is required")
    return number


def parse_integer(value: str | None, field: str, row_number: int) -> int | None:
    number = parse_decimal(value, field, row_number)
    if number is None:
        return None
    if number != number.to_integral_value():
        raise ValueError(f"row {row_number}: {field} must be a whole-number count")
    result = int(number)
    if result < 0:
        raise ValueError(f"row {row_number}: {field} cannot be negative")
    return result


def parse_required_integer(value: str | None, field: str, row_number: int) -> int:
    result = parse_integer(value, field, row_number)
    if result is None:
        raise ValueError(f"row {row_number}: {field} is required")
    return result


def parse_boolean(value: str | None, field: str, row_number: int) -> bool | None:
    text = clean(value)
    if text is None:
        return None
    normalized = text.casefold()
    if normalized in {"true", "t", "yes", "y", "1"}:
        return True
    if normalized in {"false", "f", "no", "n", "0"}:
        return False
    raise ValueError(f"row {row_number}: {field} must be true/false, yes/no, or 1/0")


def fetch_or_create_artist(cursor: psycopg.Cursor[Any], name: str) -> int:
    cursor.execute(
        """
        INSERT INTO music.artists (artist_name)
        VALUES (%s)
        ON CONFLICT (artist_name) DO NOTHING
        RETURNING artist_id
        """,
        (name,),
    )
    row = cursor.fetchone()
    if row:
        return int(row[0])
    cursor.execute("SELECT artist_id FROM music.artists WHERE artist_name = %s", (name,))
    existing = cursor.fetchone()
    if not existing:
        raise RuntimeError("Could not resolve artist after insert")
    return int(existing[0])


def fetch_or_create_album(
    cursor: psycopg.Cursor[Any], artist_id: int, album_name: str
) -> int:
    """Resolve an album by artist and title. Album_type is kept on each track."""
    cursor.execute(
        """
        INSERT INTO music.albums (artist_id, album_name)
        VALUES (%s, %s)
        ON CONFLICT (artist_id, album_name) DO NOTHING
        RETURNING album_id
        """,
        (artist_id, album_name),
    )
    row = cursor.fetchone()
    if row:
        return int(row[0])

    cursor.execute(
        """
        SELECT album_id
        FROM music.albums
        WHERE artist_id = %s AND album_name = %s
        """,
        (artist_id, album_name),
    )
    existing = cursor.fetchone()
    if not existing:
        raise RuntimeError("Could not resolve album after insert")
    return int(existing[0])


def resolve_track(
    cursor: psycopg.Cursor[Any],
    artist_id: int,
    album_id: int,
    track_name: str,
    track_values: dict[str, Any],
    source_row: int,
) -> int:
    columns = ["album_type", *TRACK_NUMERIC_COLUMNS, "spotify_streams", "most_played_on"]
    insert_columns = ["artist_id", "album_id", "track_name", *columns]
    # These identifiers come only from the fixed constants above, never from user input.
    column_sql = ", ".join(insert_columns)
    placeholders = ", ".join(["%s"] * len(insert_columns))
    values = [artist_id, album_id, track_name, *(track_values[c] for c in columns)]
    cursor.execute(
        f"""
        INSERT INTO music.tracks ({column_sql})
        VALUES ({placeholders})
        ON CONFLICT ON CONSTRAINT uq_tracks_artist_album_name DO NOTHING
        RETURNING track_id
        """,
        values,
    )
    row = cursor.fetchone()
    if row:
        return int(row[0])

    select_columns = ", ".join(["track_id", *columns])
    cursor.execute(
        f"""
        SELECT {select_columns}
        FROM music.tracks
        WHERE artist_id = %s AND album_id = %s AND track_name = %s
        """,
        (artist_id, album_id, track_name),
    )
    existing = cursor.fetchone()
    if not existing:
        raise RuntimeError("Could not resolve track after insert")
    track_id = int(existing[0])
    existing_values = dict(zip(columns, existing[1:], strict=True))
    conflicts = [key for key in columns if existing_values[key] != track_values[key]]
    if conflicts:
        names = ", ".join(conflicts)
        raise ValueError(
            f"row {source_row}: conflicting track-level values for {track_name!r} "
            f"({names}). Artist + Album + Track must have consistent track facts, including Album_type."
        )
    return track_id


def load_one_file(
    cursor: psycopg.Cursor[Any], path: Path, source_file: str
) -> tuple[int, int, int]:
    """Load a CSV using the known comma dialect and reject any ragged record."""
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(
            handle,
            dialect="excel",
            restkey=EXTRA_FIELDS_KEY,
            restval=None,
            strict=True,
        )
        headers = reader.fieldnames or []
        if len(headers) != len(set(headers)):
            raise ValueError(f"{path}: duplicate column names in CSV header")
        header_set = set(headers)
        missing = EXPECTED_COLUMNS - header_set
        extras = header_set - EXPECTED_COLUMNS
        if missing or extras:
            details = []
            if missing:
                details.append(f"missing columns: {', '.join(sorted(missing))}")
            if extras:
                details.append(f"unmapped columns: {', '.join(sorted(extras))}")
            raise ValueError(f"{path}: CSV header mismatch ({'; '.join(details)})")

        row_count = 0
        video_count = 0
        distinct_track_references: set[int] = set()
        for row_number, row in enumerate(reader, start=1):
            row_count += 1
            extra_values = row.pop(EXTRA_FIELDS_KEY, None)
            if extra_values is not None:
                raise ValueError(
                    f"{path}: row {row_number} has {len(extra_values)} extra field(s); "
                    "check quoting and comma separators"
                )
            missing_values = [column for column in headers if row.get(column) is None]
            if missing_values:
                raise ValueError(
                    f"{path}: row {row_number} is missing value(s) for: "
                    f"{', '.join(missing_values)}"
                )

            artist_name = clean(row.get("Artist"))
            track_name = clean(row.get("Track"))
            album_name = clean(row.get("Album"))
            if not artist_name or not track_name or not album_name:
                raise ValueError(
                    f"{path}: row {row_number}: Artist, Album, and Track are required"
                )

            artist_id = fetch_or_create_artist(cursor, artist_name)
            album_id = fetch_or_create_album(cursor, artist_id, album_name)

            track_values: dict[str, Any] = {
                "album_type": clean(row.get("Album_type")),
                "danceability": parse_required_decimal(row.get("Danceability"), "Danceability", row_number),
                "energy": parse_required_decimal(row.get("Energy"), "Energy", row_number),
                "loudness": parse_required_decimal(row.get("Loudness"), "Loudness", row_number),
                "speechiness": parse_required_decimal(row.get("Speechiness"), "Speechiness", row_number),
                "acousticness": parse_required_decimal(row.get("Acousticness"), "Acousticness", row_number),
                "instrumentalness": parse_required_decimal(row.get("Instrumentalness"), "Instrumentalness", row_number),
                "liveness": parse_required_decimal(row.get("Liveness"), "Liveness", row_number),
                "valence": parse_required_decimal(row.get("Valence"), "Valence", row_number),
                "tempo": parse_required_decimal(row.get("Tempo"), "Tempo", row_number),
                "duration_min": parse_required_decimal(row.get("Duration_min"), "Duration_min", row_number),
                "energy_liveness": parse_decimal(row.get("EnergyLiveness"), "EnergyLiveness", row_number),
                "spotify_streams": parse_required_integer(row.get("Stream"), "Stream", row_number),
                "most_played_on": clean(row.get("most_playedon")),
            }
            if track_values["album_type"] is None:
                raise ValueError(f"row {row_number}: Album_type is required")
            if track_values["most_played_on"] is None:
                raise ValueError(f"row {row_number}: most_playedon is required")

            track_id = resolve_track(
                cursor, artist_id, album_id, track_name, track_values, row_number
            )
            distinct_track_references.add(track_id)

            # Title and Channel are deliberately treated as text, including numeric-looking strings.
            video_values = {
                "video_title": clean(row.get("Title")),
                "channel_name": clean(row.get("Channel")),
                "views": parse_integer(row.get("Views"), "Views", row_number),
                "likes": parse_integer(row.get("Likes"), "Likes", row_number),
                "comments": parse_integer(row.get("Comments"), "Comments", row_number),
                "is_licensed": parse_boolean(row.get("Licensed"), "Licensed", row_number),
                "is_official_video": parse_boolean(row.get("official_video"), "official_video", row_number),
            }
            if any(value is not None for value in video_values.values()):
                cursor.execute(
                    """
                    INSERT INTO music.youtube_videos (
                        track_id, video_title, channel_name, views, likes, comments,
                        is_licensed, is_official_video, source_file, source_row_number
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        track_id,
                        video_values["video_title"],
                        video_values["channel_name"],
                        video_values["views"],
                        video_values["likes"],
                        video_values["comments"],
                        video_values["is_licensed"],
                        video_values["is_official_video"],
                        source_file,
                        row_number,
                    ),
                )
                video_count += 1

    return row_count, len(distinct_track_references), video_count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path, help="CSV files to load")
    parser.add_argument(
        "--replace", action="store_true",
        help="DESTRUCTIVE: truncate all project tables and reload the supplied files in one transaction",
    )
    args = parser.parse_args()

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("ERROR: DATABASE_URL is not set. Use the trusted music_owner connection.", file=sys.stderr)
        return 2

    for path in args.files:
        if not path.is_file():
            print(f"ERROR: CSV file not found: {path}", file=sys.stderr)
            return 2

    try:
        with psycopg.connect(dsn) as conn:
            with conn.cursor() as cursor:
                if args.replace:
                    print("Replacing music schema data inside one transaction...")
                    cursor.execute(
                        "TRUNCATE TABLE music.youtube_videos, music.tracks, music.albums, music.artists RESTART IDENTITY CASCADE"
                    )
                else:
                    print("Loading without truncating existing data; duplicate source-file rows will fail safely.")

                totals = {"rows": 0, "track_references": 0, "videos": 0}
                for path in args.files:
                    row_count, track_count, video_count = load_one_file(
                        cursor, path, path.as_posix()
                    )
                    totals["rows"] += row_count
                    totals["track_references"] += track_count
                    totals["videos"] += video_count
                    print(
                        f"Loaded {path}: {row_count:,} source rows, "
                        f"{track_count:,} distinct track references, {video_count:,} video observations"
                    )

        print(
            "Committed. "
            f"Source rows={totals['rows']:,}; "
            f"distinct track references across files={totals['track_references']:,}; "
            f"video observations={totals['videos']:,}."
        )
        return 0
    except (OSError, UnicodeError, csv.Error, ValueError, psycopg.Error) as exc:
        print(f"ERROR: load rolled back: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
