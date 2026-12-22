from src.probe.archive import profile_csv


def test_profile_detects_cp874_thai_headers(tmp_path):
    path = tmp_path / "thai.csv"
    path.write_bytes("วันที่,สถานี,ค่า\n2564-01-01,บางนา,25\n".encode("cp874"))
    result = profile_csv(str(path))
    assert result["encoding"] == "cp874"
    assert result["has_bom"] is False
    assert result["columns"] == ["วันที่", "สถานี", "ค่า"]
    assert result["rows"] == 1


def test_profile_detects_utf8_bom(tmp_path):
    path = tmp_path / "bom.csv"
    path.write_bytes("\ufeffdate,PM25\n2564-01-01,25\n".encode("utf-8"))
    result = profile_csv(str(path))
    assert result["encoding"] == "utf-8-sig"
    assert result["has_bom"] is True
    assert result["columns"] == ["date", "PM25"]


def test_profile_plain_utf8_without_bom_has_no_bom(tmp_path):
    path = tmp_path / "plain.csv"
    path.write_bytes("date,PM25\n2564-01-01,25\n".encode("utf-8"))
    result = profile_csv(str(path))
    assert result["encoding"] == "utf-8"
    assert result["has_bom"] is False


def test_profile_flags_sentinels(tmp_path):
    path = tmp_path / "sentinel.csv"
    path.write_text("date,PM25\n2564-01-01,-1\n2564-01-02,999\n2564-01-03,-\n", encoding="utf-8")
    result = profile_csv(str(path))
    assert result["sentinel_candidates"]["PM25"]["-1"] == 1
    assert result["sentinel_candidates"]["PM25"]["999"] == 1
    assert result["sentinel_candidates"]["PM25"]["-"] == 1
    assert result["date_range"] == ("2564-01-01", "2564-01-03")
    assert result["null_share"]["PM25"] == 0.0


def test_profile_counts_decimal_sentinels_and_empty_and_zero(tmp_path):
    path = tmp_path / "decimal.csv"
    path.write_text("date,PM25\n2564-01-01,-1.0\n2564-01-02,999.0\n2564-01-03,0.0\n2564-01-04,0\n2564-01-05,\n", encoding="utf-8")
    result = profile_csv(str(path))
    counts = result["sentinel_candidates"]["PM25"]
    assert counts["-1"] == 1
    assert counts["999"] == 1
    assert counts["0"] == 2
    assert counts[""] == 1
    assert result["null_share"]["PM25"] == 0.2


def test_profile_month_first_dates(tmp_path):
    path = tmp_path / "mdy.csv"
    path.write_text("Date,PM25\n1/31/2021,20\n12/1/2021,30\n", encoding="utf-8")
    assert profile_csv(str(path))["date_range"] == ("2021-01-31", "2021-12-01")


def test_read_text_returns_text_encoding_and_bom(tmp_path):
    from src.probe.archive import read_text

    bom = tmp_path / "bom.csv"
    bom.write_bytes("\ufeffdate\n".encode("utf-8"))
    assert read_text(str(bom)) == ("date\n", "utf-8-sig", True)
    thai = tmp_path / "thai.csv"
    thai.write_bytes("วันที่\n".encode("cp874"))
    assert read_text(str(thai)) == ("วันที่\n", "cp874", False)
