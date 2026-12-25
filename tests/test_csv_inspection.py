from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO

from scripts.inspect_csv import classify, print_file_report


def test_classify_preserves_semantic_text_separately() -> None:
    assert classify("2048") == "integer"
    assert classify("0") == "boolean_like"
    assert classify("3.420000") == "decimal"
    assert classify("") == "empty"
    assert classify("Official Video") == "text"


def test_inspector_reports_duplicate_artist_track_but_not_full_key(tmp_path) -> None:
    source = tmp_path / "sample.csv"
    source.write_text(
        "Artist,Track,Album,Album_type,EnergyLiveness\n"
        "A,T,Album 1,album,1.2\n"
        "A,T,Album 2,album,1.2\n"
        "A,T,Album 3,album,1.2\n",
        encoding="utf-8",
    )
    output = StringIO()
    with redirect_stdout(output):
        print_file_report(source)
    report = output.getvalue()
    assert "Artist+Track duplicate rows after first': 2" in report
    assert "Artist+Album+Track duplicate rows after first': 0" in report


def test_inspector_reports_ragged_records(tmp_path) -> None:
    source = tmp_path / "ragged.csv"
    source.write_text(
        "Artist,Track,Album\n"
        "A,T,Album,EXTRA\n"
        "B,T2\n",
        encoding="utf-8",
    )
    output = StringIO()
    with redirect_stdout(output):
        print_file_report(source)
    report = output.getvalue()
    assert "Rows with extra fields: 1" in report
    assert "Rows with missing fields: 1" in report
