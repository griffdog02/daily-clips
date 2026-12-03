from datetime import date

from app.services.documents import long_date, output_filenames


def test_output_filenames():
    names = output_filenames(date(2026, 12, 1))
    assert sorted(names.values()) == [
        "Daily Clips - 2026-12-01.docx",
        "Daily Clips - 2026-12-01.html",
        "Daily Clips - 2026-12-01.txt",
        "Processing Report - 2026-12-01.txt",
    ]


def test_long_date_has_no_leading_zero():
    assert long_date(date(2026, 12, 1)) == "December 1, 2026"
