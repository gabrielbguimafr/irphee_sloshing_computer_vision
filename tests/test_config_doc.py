"""Model of the Configuration page: edit a .toml without losing its comments."""

from pathlib import Path

import pytest

pytest.importorskip("tomlkit")

from slosh.config import load_config  # noqa: E402
from slosh.gui.config_doc import ConfigDoc, rel_path  # noqa: E402

EXAMPLE = Path(__file__).parents[1] / "tests" / "fixtures" / "config_example.toml"


def test_values_have_every_default():
    v = ConfigDoc.load(EXAMPLE).values()
    assert v[""]["name"] == "example"
    assert v["roi"] == {"y_min": 990, "y_max": 2000, "x_min": 380, "x_max": 1580}
    assert v["detection"]["threshold"] is None and v["detection"]["y_max_search_freq"] == {}
    assert v["reading"]["decoder"] == "auto" and len(v["runs"]["freq"]) == 18


def test_editing_keeps_comments_and_alignment(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    doc = ConfigDoc.load(path)
    v = doc.values()
    v["tank"]["water_depth_mm"] = 410.0          # spin boxes give floats: written as 410
    v["runs"]["t_start"][0] = 95.0
    v["detection"]["threshold"] = -0.002          # optional key added
    v["detection"]["y_max_search_freq"] = {"0950": 555}
    v["roi_x_freq"] = {"0950": [400, 1560]}
    doc.update(v)
    doc.save()
    text = path.read_text(encoding="utf-8")
    assert "# window containing the free surface" in text          # comments kept
    assert "water_depth_mm = 410\n" in text
    assert 't_start = [  95,    90,    60,' in text                # alignment kept
    c = load_config(path)
    assert c.water_depth_mm == 410 and c.runs[0].t_start == 95 and c.threshold == -0.002
    assert c.y_max_for("0950") == 555 and c.roi_for("0950").x0 == 399

    v = ConfigDoc.load(path).values()
    v["detection"]["threshold"] = None            # removed again
    v["roi_x_freq"] = {}
    d2 = ConfigDoc.load(path)
    d2.update(v)
    d2.save()
    c = load_config(path)
    assert c.threshold is None and c.roi_x_freq == {}


def test_unchanged_document_is_written_identically(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    doc = ConfigDoc.load(path)
    doc.update(doc.values())
    assert doc.dumps() == EXAMPLE.read_text(encoding="utf-8")


def test_invalid_configuration_is_never_written(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    doc = ConfigDoc.load(path)
    v = doc.values()
    v["detection"]["filter_mode"] = "Q_sideways"
    doc.update(v)
    with pytest.raises(ValueError, match="filter_mode"):
        doc.save()
    assert path.read_text(encoding="utf-8") == EXAMPLE.read_text(encoding="utf-8")
    assert not list(tmp_path.glob(".*checking*"))


def test_new_configuration_from_the_template(tmp_path):
    doc = ConfigDoc.new("my_test")
    v = doc.values()
    v["paths"].update(video="videos/t_{freq}.mp4", output_data="../results/my_test/data",
                      output_figures="../results/my_test/figures")
    v["runs"].update(freq=["0900", "0950"], t_start=[40.0, 40.0], t_end=[90.0, 90.5])
    doc.update(v)
    p = doc.save(tmp_path / "cfg" / "my_test.toml") if (tmp_path / "cfg").mkdir() is None else None
    c = load_config(p)
    assert c.name == "my_test" and [r.freq for r in c.runs] == ["0900", "0950"]
    assert c.runs[1].t_end == 90.5 and c.output_data == tmp_path / "results" / "my_test" / "data"
    assert "# window containing the free surface" in p.read_text(encoding="utf-8")


def test_legacy_names_are_converted(tmp_path):
    path = tmp_path / "old.toml"
    path.write_text('nome = "x"\n[caminhos]\nvideo = "v_{freq}.mp4"\nsaida_dados = "d"\n'
                    "[roi]\ny_min = 1\ny_max = 10\nx_min = 1\nx_max = 10\n"
                    "[roi_dots]\ny_min = 1\ny_max = 10\nx_min = 1\nx_max = 10\n"
                    '[ensaios]\nfreq = ["0900"]\nt_inicio = [1]\nt_final = [2]\n', encoding="utf-8")
    doc = ConfigDoc.load(path)
    assert doc.converted and doc.values()["paths"]["output_data"] == "d"
    doc.save()
    text = path.read_text(encoding="utf-8")
    assert "[paths]" in text and "t_start" in text and "caminhos" not in text


def test_relative_paths(tmp_path):
    assert rel_path(tmp_path / "results" / "x", tmp_path / "configs") == "../results/x"


def test_line_endings_are_kept(tmp_path):
    from slosh.gui.config_doc import ConfigDoc
    for nl in ("\r\n", "\n"):
        p = tmp_path / f"c{len(nl)}.toml"
        text = EXAMPLE.read_text(encoding="utf-8")
        p.write_bytes(text.replace("\n", nl).encode("utf-8"))
        doc = ConfigDoc.load(p)
        doc.update({"tank": {"width_mm": 321}})
        doc.save()
        raw = p.read_bytes()
        assert b"width_mm = 321" in raw
        assert (b"\r\n" in raw) == (nl == "\r\n") and raw.count(b"\n") == text.count("\n")


def test_px_to_mm_keeps_its_precision():
    from slosh.gui.configuration import keep_precise
    assert keep_precise(0.431034483, 0.43103448275862, 9) == 0.43103448275862     # shown rounded, not edited
    assert keep_precise(0.432, 0.43103448275862, 9) == 0.432                       # edited
