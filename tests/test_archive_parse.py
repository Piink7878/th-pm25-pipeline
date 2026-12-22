from datetime import date

import pytest

from src.ingest.archive_parse import parse_archive_csv


def _csv(tmp_path, body: str, encoding: str = "utf-8", name: str = "f.csv") -> str:
    path = tmp_path / name
    path.write_bytes(body.encode(encoding))
    return str(path)


def _values(result) -> dict:
    return {(d.station_id, d.date_bkk): d.pm25 for d in result.days}


def test_melts_wide_to_long_and_skips_empty_cells(tmp_path):
    path = _csv(tmp_path, "Date,10T,11T\n01/01/2021,5.5,\n01/13/2021,,7\n")
    result = parse_archive_csv(path, 2564)
    assert _values(result) == {
        ("10t", date(2021, 1, 1)): 5.5,
        ("11t", date(2021, 1, 13)): 7.0,
    }
    assert result.rows_read == 2


def test_cp874_thai_headers_parse(tmp_path):
    path = _csv(tmp_path, "Date,บางนา\n01/13/2021,12\n", encoding="cp874")
    result = parse_archive_csv(path, 2564)
    assert result.encoding == "cp874"
    assert _values(result) == {("บางนา", date(2021, 1, 13)): 12.0}


def test_date_order_detected_per_file(tmp_path):
    mdy = parse_archive_csv(_csv(tmp_path, "Date,10T\n12/31/2024,1\n", name="m.csv"), 2567)
    dmy = parse_archive_csv(_csv(tmp_path, "Date,10T\n31/12/2024,1\n", name="d.csv"), 2567)
    assert mdy.date_order == "MDY"
    assert dmy.date_order == "DMY"
    assert [d.date_bkk for d in mdy.days] == [date(2024, 12, 31)]
    assert [d.date_bkk for d in dmy.days] == [date(2024, 12, 31)]


def test_ambiguous_or_wrong_year_dates_raise(tmp_path):
    ambiguous = _csv(tmp_path, "Date,10T\n01/02/2024,1\n02/01/2024,2\n", name="a.csv")
    wrong_year = _csv(tmp_path, "Date,10T\n12/31/2023,1\n", name="w.csv")
    with pytest.raises(ValueError, match="ambiguous or wrong-year dates"):
        parse_archive_csv(ambiguous, 2567)
    with pytest.raises(ValueError, match="ambiguous or wrong-year dates"):
        parse_archive_csv(wrong_year, 2567)


def test_duplicate_date_keeps_first_and_counts(tmp_path):
    path = _csv(tmp_path, "Date,10T\n01/13/2021,1\n01/13/2021,9\n01/14/2021,2\n")
    result = parse_archive_csv(path, 2564)
    assert _values(result) == {
        ("10t", date(2021, 1, 13)): 1.0,
        ("10t", date(2021, 1, 14)): 2.0,
    }
    assert result.duplicate_dates == 1
    assert result.rows_read == 3


def test_blank_trailing_rows_counted_not_emitted(tmp_path):
    path = _csv(tmp_path, "Date,10T\n01/13/2021,1\n" + ",\n" * 2000 + "01/14/2021,2\n")
    result = parse_archive_csv(path, 2564)
    assert len(result.days) == 2
    assert result.blank_rows == 2000
    assert result.rows_read == 2


def test_old_new_columns_merge_with_new_winning_and_conflicts_counted(tmp_path):
    path = _csv(
        tmp_path,
        "Date,72T(เก่า),72T(ใหม่),10T\n"
        "01/13/2021,1,2,3\n"
        "01/14/2021,4,,5\n"
        "01/15/2021,,6,\n"
        "01/16/2021,7,7,\n",
    )
    result = parse_archive_csv(path, 2564)
    assert _values(result) == {
        ("72t", date(2021, 1, 13)): 2.0,
        ("72t", date(2021, 1, 14)): 4.0,
        ("72t", date(2021, 1, 15)): 6.0,
        ("72t", date(2021, 1, 16)): 7.0,
        ("10t", date(2021, 1, 13)): 3.0,
        ("10t", date(2021, 1, 14)): 5.0,
    }
    assert result.code_merge_conflicts == 1


def test_station_ids_lowercased_and_trimmed(tmp_path):
    path = _csv(tmp_path, "Date, 10T ,ABC\n01/13/2021,1,2\n")
    result = parse_archive_csv(path, 2564)
    assert {d.station_id for d in result.days} == {"10t", "abc"}


def test_non_numeric_cell_skipped_and_counted(tmp_path):
    path = _csv(tmp_path, "Date,10T,11T\n01/13/2021,-,N/A\n01/14/2021,3,\n")
    result = parse_archive_csv(path, 2564)
    assert _values(result) == {("10t", date(2021, 1, 14)): 3.0}
    assert result.non_numeric_cells == 2


def test_negative_and_over_1000_kept_but_counted_out_of_range(tmp_path):
    path = _csv(tmp_path, "Date,10T,11T\n01/13/2021,-1,1001\n01/14/2021,1000,0\n")
    result = parse_archive_csv(path, 2564)
    assert len(result.days) == 4
    assert result.out_of_range_cells == 2


def test_utf8_with_and_without_bom_parse(tmp_path):
    with_bom = parse_archive_csv(_csv(tmp_path, "\ufeffDate,10T\n01/13/2021,1\n", name="b.csv"), 2564)
    without = parse_archive_csv(_csv(tmp_path, "Date,10T\n01/13/2021,1\n", name="p.csv"), 2564)
    assert with_bom.encoding == "utf-8-sig"
    assert without.encoding == "utf-8"
    assert _values(with_bom) == _values(without) == {("10t", date(2021, 1, 13)): 1.0}


def test_suffixed_header_with_trailing_space_merges_with_plain_code(tmp_path):
    path = _csv(tmp_path, "Date,72T,72T(ใหม่) \n01/13/2021,1,2\n")
    result = parse_archive_csv(path, 2564)
    assert _values(result) == {("72t", date(2021, 1, 13)): 2.0}
    assert result.code_merge_conflicts == 1


@pytest.mark.parametrize(
    "header",
    ["Date,10T,\n01/13/2021,1,2\n", "Date,10T,10T\n01/13/2021,1,2\n",
     "Date,10T,Average\n01/13/2021,1,2\n", "Date,10T,MEAN\n01/13/2021,1,2\n",
     "Date,10T,total\n01/13/2021,1,2\n", "Date,10T,avg\n01/13/2021,1,2\n",
     "Date,72T(ใหม่),72T(ใหม่)\n01/13/2021,1,2\n", "Date,10T,10T \n01/13/2021,1,2\n"],
)
def test_unexpected_headers_raise(tmp_path, header):
    with pytest.raises(ValueError, match="unexpected station header"):
        parse_archive_csv(_csv(tmp_path, header), 2564)


def test_values_without_date_raise(tmp_path):
    path = _csv(tmp_path, "Date,10T\n,5\n01/13/2021,1\n")
    with pytest.raises(ValueError, match="values without a date"):
        parse_archive_csv(path, 2564)


def test_priority_new_over_plain_over_old(tmp_path):
    path = _csv(
        tmp_path,
        "Date,72T(เก่า),72T,72T(ใหม่)\n"
        "01/13/2021,2,2,2\n"
        "01/14/2021,1,2,3\n"
        "01/15/2021,1,2,\n"
        "01/16/2021,,5,6\n",
    )
    result = parse_archive_csv(path, 2564)
    assert _values(result) == {
        ("72t", date(2021, 1, 13)): 2.0,
        ("72t", date(2021, 1, 14)): 3.0,
        ("72t", date(2021, 1, 15)): 2.0,
        ("72t", date(2021, 1, 16)): 6.0,
    }
    assert result.code_merge_conflicts == 3


def test_same_priority_case_variant_columns_raise(tmp_path):
    path = _csv(tmp_path, "Date,10T,10t\n01/13/2021,5,6\n")
    with pytest.raises(ValueError, match="unexpected station header"):
        parse_archive_csv(path, 2564)


def test_repeated_date_header_raises(tmp_path):
    path = _csv(tmp_path, "Date,10T,Date\n01/13/2021,5,01/13/2021\n")
    with pytest.raises(ValueError, match="unexpected station header"):
        parse_archive_csv(path, 2564)
