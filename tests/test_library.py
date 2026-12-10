"""Configuration library and import of MATLAB parameter files."""

import os
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("tomlkit")

from slosh import library as L  # noqa: E402
from slosh.calibration import Calibration, export_matlab, load_for_config  # noqa: E402
from slosh.config import load_config  # noqa: E402
from slosh.matlab_params import depth_from_code, import_matlab_params, params_to_values, parse_matlab_params  # noqa: E402

EXAMPLE = Path(__file__).parents[1] / "tests" / "fixtures" / "config_example.toml"

BLOCK = """064 1150 DADOS
MODO_FILTRO = 'M_zero_cross';   % the filter
METODO_DOTS = 'template';
offset_L_default = -577;   % ajuste com base na geometria do seu setup
margem_parede_px = 6;
y_max_busca_roi = 710;
w_tanque_mm  = 500;
h_agua_mm    = 115;
y_min = 1700;  y_max = 2583;
x_min = 273;  x_max = 1539;
w_roi = x_max - x_min + 1;   % an expression: not needed
y_dot_min = 1930;
y_dot_max = 2066;
x_dot_min = x_min;
x_dot_max = x_max;
freq = {'0960','0970',...
        '0980'}; % hauteur 1150
t_inicio = [ 10,   20,  20 ];
t_final  = [ 40,   40,  40 ];
janela_busca = 250;
"""


def test_parse_matlab_block():
    p = parse_matlab_params(BLOCK)
    assert p["MODO_FILTRO"] == "M_zero_cross" and p["h_agua_mm"] == 115
    assert (p["y_min"], p["y_max"], p["x_min"], p["x_max"]) == (1700, 2583, 273, 1539)   # two per line
    assert p["x_dot_min"] == 273 and p["x_dot_max"] == 1539                            # references
    assert p["freq"] == ["0960", "0970", "0980"]                                       # continuation
    assert p["t_inicio"] == [10, 20, 20] and "w_roi" not in p


def test_values_and_notes():
    v, notes = params_to_values(parse_matlab_params(BLOCK))
    assert v["detection"] == {"filter_mode": "M_zero_cross", "wall_margin_px": 6, "y_max_search": 710,
                              "search_window": 250}
    assert v["roi_dots"]["y_min"] == 1930 and v["runs"]["t_end"] == [40, 40, 40]
    assert any("offset_L_default" in n for n in notes) and not any("MISSING" in n for n in notes)
    v, notes = params_to_values(parse_matlab_params("y_min = 1;\nfreq = {'0900','0910'};\nt_inicio = [1];"),
                                depth_hint=90.0)
    assert v["tank"]["water_depth_mm"] == 90.0
    assert any("folder name" in n for n in notes) and any("MODO_FILTRO" in n for n in notes)
    assert any("2 frequencies but 1 values of t_start" in n for n in notes)
    assert any("MISSING: [roi] y_max" in n for n in notes)
    assert depth_from_code("1150") == 115 and depth_from_code("4000") == 400 and depth_from_code("0900") == 90


def _matlab_calibration(folder: Path, roi_dots, enhance):
    cal = Calibration(y_ref=500.0, rest_center_x=900.0, px_to_mm=0.43, rest=(240, 50, 940, 50), tpl_l=None,
                      tpl_r=None, offset_l=-577, offset_r=575, dot_enhance=enhance, roi_dots_matlab=roi_dots)
    export_matlab(cal, folder)


def test_import_takes_the_settings_of_the_calibration(tmp_path):
    exp = tmp_path / "exp"
    (exp / "1150" / "dados_brutos").mkdir(parents=True)
    (exp / "064 1150 DADOS.txt").write_text(BLOCK, encoding="utf-8")
    _matlab_calibration(exp / "1150" / "dados_brutos", (1960, 2066, 273, 1539), True)
    for f in ("0960", "0970", "0980"):
        (exp / "1150" / f"064_1150_{f}.mp4").write_bytes(b"0")
    out, notes = import_matlab_params(exp / "064 1150 DADOS.txt", tmp_path / "configs" / "064_1150.toml",
                                      experiment=exp)
    cfg = load_config(out)
    assert cfg.name == "064_1150" and cfg.water_depth_mm == 115 and cfg.filter_mode == "M_zero_cross"
    assert cfg.description.startswith("series 064, water depth 115 mm")
    assert [r.freq for r in cfg.runs] == ["0960", "0970", "0980"] and all(r.video.is_file() for r in cfg.runs)
    # the calibration was made with another dot band and with enhancement: those are used
    assert (cfg.roi_dots.y0 + 1, cfg.dot_enhance) == (1960, True)
    assert any("calibration's is used" in n for n in notes) and any("dot_enhance = True" in n for n in notes)
    from slosh.calibration import check_compatible, load_matlab_calibration
    m = load_matlab_calibration(cfg.decay_calibration, cfg.wall_offsets)    # the MATLAB one matches the config
    r = cfg.roi_dots
    check_compatible(m, (r.y0 + 1, r.y1, r.x0 + 1, r.x1), cfg.dot_enhance)
    cfg.calibration = tmp_path / "no_calibration.json"                     # (never a real results folder)
    with pytest.raises(FileNotFoundError, match="only used for comparison"):   # but it is never used to process
        load_for_config(cfg, log=lambda *_: None)
    assert "# what this series is" in out.read_text(encoding="utf-8")        # template comments kept


def test_scan_and_summary(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "a.toml").write_text(EXAMPLE.read_text(encoding="utf-8").replace('name = "example"', 'name = "A"'),
                                encoding="utf-8")
    (lib / "broken.toml").write_text("not = = toml", encoding="utf-8")
    infos = L.scan([lib], extra=[lib / "a.toml"])                 # each file once
    assert [i.name for i in infos] == ["A", "broken"]
    a, bad = infos
    assert a.ok and a.depth_mm == 400 and a.n_runs == 18 and "depth 400 mm" in a.summary()
    assert not bad.ok and "cannot be read" in bad.summary()


def test_duplicate_same_and_other_depth(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    src = lib / "base.toml"
    src.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    cal = tmp_path / "results" / "example" / "data" / "calibration.json"
    cfg0 = load_config(src)
    same = L.duplicate(src, lib / "filter_test.toml", "filter test", "same setup, Lab_b_rise")
    c = load_config(same)
    assert c.name == "filter test" and c.description == "same setup, Lab_b_rise"
    assert c.output_data.parent.name == "filter_test"                 # its own results folder
    assert c.water_depth_mm == 400 and c.video_pattern
    assert Path(c.video_for("0900")).resolve() == Path(cfg0.video_for("0900")).resolve()
    other = L.duplicate(src, lib / "d115.toml", "depth 115", depth_mm=115.0)
    c2 = load_config(other)
    assert c2.water_depth_mm == 115 and c2.decay_calibration is None
    assert c2.calibration == c2.output_data / "calibration.json"       # to be calibrated
    assert "# window containing the free surface" in other.read_text(encoding="utf-8")
    with pytest.raises(FileExistsError):
        L.duplicate(src, other, "again")
    assert not cal.exists()


def test_library_window(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    ini = str(tmp_path / "s.ini")
    monkeypatch.setattr("slosh.gui.processing._settings", lambda: QSettings(ini, QSettings.IniFormat))
    lib = tmp_path / "lib"
    lib.mkdir()
    for n, d in (("deep", 400), ("shallow", 115)):
        text = EXAMPLE.read_text(encoding="utf-8").replace('name = "example"', f'name = "{n}"')
        (lib / f"{n}.toml").write_text(text.replace("water_depth_mm = 400", f"water_depth_mm = {d}"), encoding="utf-8")
    from slosh.gui.library_dialog import LibraryDialog
    from slosh.gui.processing import library_folder, set_library_folder
    set_library_folder(lib)
    assert library_folder() == lib
    d = LibraryDialog(None, extra=[lib / "deep.toml"], current=lib / "deep.toml")
    names = [d.tree.topLevelItem(i).text(0) for i in range(d.tree.topLevelItemCount())]
    assert names == ["deep", "shallow"]
    assert d.selected() == lib / "deep.toml"                           # the current one is selected
    d.search.setText("115")
    visible = [d.tree.topLevelItem(i).text(0) for i in range(d.tree.topLevelItemCount())
               if not d.tree.topLevelItem(i).isHidden()]
    assert visible == ["shallow"]
    d.search.setText("")
    used = []
    d.use_requested.connect(used.append)
    d._use()
    assert used == [lib / "deep.toml"]
    trashed = []
    monkeypatch.setattr("slosh.gui.library_dialog.QFile.moveToTrash", lambda p: trashed.append(p) or True)
    monkeypatch.setattr("slosh.gui.library_dialog.QMessageBox.question", lambda *a: 0x00004000)   # Yes
    d2 = LibraryDialog(None, extra=[])
    d2.tree.setCurrentItem(d2.tree.topLevelItem(1))
    d2._trash()
    assert trashed == [str(lib / "shallow.toml")]


def test_opening_a_config_without_videos_while_a_frame_is_read(tmp_path, monkeypatch):
    """Regression: a frame of the previous configuration arriving after the
    video list became empty crashed the preview (Path(None))."""
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import sys
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *e: errors.append(e[1]))
    from slosh.gui.configuration import ConfigurationPage
    page = ConfigurationPage()
    page.open(EXAMPLE, force=True)
    stale = page._token                                 # a frame request of the configuration with videos
    page.video_edit.setText(str(tmp_path / "nothing_{freq}.mp4"))
    page._videos_changed()                              # no video any more: the list empties
    assert page.preview_video.count() == 0
    page._preview_ready(stale, (np.zeros((10, 10, 3), np.uint8), 30.0), "")     # the old frame arrives
    app.processEvents()
    assert not errors and page._preview_img is None
