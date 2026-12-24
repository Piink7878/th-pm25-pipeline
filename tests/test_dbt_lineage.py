from scripts.dbt_lineage import mermaid


def test_lineage_has_models_and_sources_only_with_edges():
    manifest = {
        "nodes": {
            "model.pm25.clean_station_hour": {
                "resource_type": "model", "schema": "clean", "name": "clean_station_hour",
                "depends_on": {"nodes": ["source.pm25.raw.air4thai_station_hour", "test.pm25.some_test"]},
            },
            "test.pm25.some_test": {"resource_type": "test", "schema": "x", "name": "some_test",
                                    "depends_on": {"nodes": []}},
        },
        "sources": {
            "source.pm25.raw.air4thai_station_hour": {"schema": "raw", "name": "air4thai_station_hour"},
        },
    }
    text = mermaid(manifest)
    assert text.splitlines()[0] == "graph LR"
    assert 'model_pm25_clean_station_hour["clean.clean_station_hour"]' in text
    assert 'source_pm25_raw_air4thai_station_hour["raw.air4thai_station_hour"]' in text
    assert "source_pm25_raw_air4thai_station_hour --> model_pm25_clean_station_hour" in text
    assert "test" not in text


def test_main_exits_1_when_the_manifest_is_missing(tmp_path, capsys):
    from scripts.dbt_lineage import main
    assert main(["--manifest", str(tmp_path / "none.json"), "--out", str(tmp_path / "out.md")]) == 1
    assert "run scripts/run_dbt.py -- parse first" in capsys.readouterr().err
    assert not (tmp_path / "out.md").exists()
