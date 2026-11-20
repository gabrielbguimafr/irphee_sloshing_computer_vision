"""Output file names: current names and legacy MATLAB names."""

from slosh.filenames import (
    classify_name,
    find_response,
    find_series,
    response_name,
    series_freqs,
    series_name,
)


def test_current_names():
    assert series_name("cm_x", "0960") == "cm_x_0960.dat"
    assert series_name("result", "0960") == "result_0960.npz"
    assert response_name("phase") == "response_phase.dat"


def test_classify_current_and_legacy():
    assert classify_name("cm_y_0960.dat") == ("series", "cm_y", "0960")
    assert classify_name("dados_movimento_cm_y_0960.dat") == ("series", "cm_y", "0960")
    assert classify_name("dados_movimento_cm_1000d.dat") == ("series", "cm_x", "1000d")
    assert classify_name("dados_fase.dat") == ("response", "phase", None)
    assert classify_name("response_surface.dat") == ("response", "surface", None)
    assert classify_name("dados_barras_erro_std.dat") is None
    assert classify_name("notes.txt") is None


def test_find_prefers_current_name(tmp_path):
    (tmp_path / "dados_movimento_tanque_0960.dat").write_text("1")
    assert find_series(tmp_path, "tank", "0960").name == "dados_movimento_tanque_0960.dat"
    (tmp_path / "tank_0960.dat").write_text("1")
    assert find_series(tmp_path, "tank", "0960").name == "tank_0960.dat"
    assert find_series(tmp_path, "tank", "0970") is None
    (tmp_path / "dados_fase.dat").write_text("1")
    assert find_response(tmp_path, "phase").name == "dados_fase.dat"


def test_series_freqs_mixes_names_and_skips_decay(tmp_path):
    for n in ["cm_x_0950.dat", "dados_movimento_cm_0900.dat", "dados_movimento_cm_1000d.dat",
              "dados_movimento_cm_y_0970.dat"]:
        (tmp_path / n).write_text("1")
    assert series_freqs(tmp_path, "cm_x") == ["0900", "0950"]
    assert series_freqs(tmp_path, "cm_x", include_decay=True) == ["0900", "0950", "1000d"]
