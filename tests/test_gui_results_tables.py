"""Results: tables from elsewhere (.csv, .xlsx, .dat) plotted with the results, and Export data."""

import os

import numpy as np
import pytest

from slosh.gui.results_data import VIEW_BY_KEY, build_curves, load_table, scan_folder
from slosh.matlab_compat import save_ascii

PAPER = "Omega;X paper (%)\n0,90;1,0\n0,95;5,2\n1,00;3,5\n"


def _results(folder):
    folder.mkdir(parents=True, exist_ok=True)
    om = [0.96, 0.97]
    save_ascii(folder / "response_cm_x.dat", np.column_stack([om, [2.0, 2.5], [0.1, 0.1]]))
    for f in ("0960", "0970"):
        t = np.arange(1, 601) / 60
        save_ascii(folder / f"cm_x_{f}.dat", np.column_stack([t, 20 * np.sin(2 * np.pi * 1.2 * t)]))
    return folder


def _paper(tmp_path, text=PAPER):
    p = tmp_path / "paper.csv"
    p.write_text(text, encoding="utf-8")
    return p


# ---------------------------------------------------------------- data (no Qt)
def test_a_table_goes_on_the_plot_chosen(tmp_path):
    res = scan_folder(_results(tmp_path / "data"))
    paper = load_table(_paper(tmp_path))
    assert paper.is_table and paper.table_targets() == {"other"}
    assert not paper.has_view(VIEW_BY_KEY["r_cm_x"]) and paper.has_view(VIEW_BY_KEY["other"])
    paper.plots[0].target = "r_cm_x"
    paper.plots[0].y_scale = 2.0
    paper.color = "#e5534b"
    curves = build_curves(VIEW_BY_KEY["r_cm_x"], [res, paper])
    assert [c.table for c in curves] == [False, True]
    c = curves[1]
    assert c.label == "paper" and c.color == "#e5534b" and c.linestyle == "none" and c.marker == "o"
    np.testing.assert_allclose(c.y, [2.0, 10.4, 7.0])               # × 2 (units)
    assert build_curves(VIEW_BY_KEY["other"], [res, paper]) == []   # it left the plot of the tables
    paper.visible = False
    assert len(build_curves(VIEW_BY_KEY["r_cm_x"], [res, paper])) == 1


def test_several_curves_of_one_table_get_their_names_and_colours(tmp_path):
    t = load_table(_paper(tmp_path, "Omega;A;Omega;B\n0,9;1;0,9;2\n1,0;2;1,0;3\n"))
    curves = build_curves(VIEW_BY_KEY["other"], [t])
    assert [c.label for c in curves] == ["paper · A", "paper · B"]
    assert curves[0].color != curves[1].color and curves[0].marker != curves[1].marker
    t.plots[0].curves[1].label = "Theory"
    t.plots[0].style = "line"
    curves = build_curves(VIEW_BY_KEY["other"], [t])
    assert curves[1].label == "Theory" and curves[1].marker == "" and curves[1].linestyle == "-"


# ---------------------------------------------------------------- on the page
pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module")
def app():
    QSettings.setDefaultFormat(QSettings.IniFormat)
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def page(app):
    from slosh.gui.results import ResultsPage
    p = ResultsPage()
    p.resize(1100, 700)
    p.show()
    yield p
    p.close()


def test_a_dropped_table_is_proposed_on_the_plot_shown(page, tmp_path, monkeypatch):
    page.add_folder(_results(tmp_path / "data"))
    page.select_view("r_cm_x")
    seen = []

    def dialog(dlg):
        seen.append((dlg.target_box.currentData(), dlg.style_box.currentData(), dlg.curves.rowCount()))
        dlg.y_scale.setValue(0.5)
        dlg.curves.cellWidget(0, 3).setText("Bäuerlein & Avila (JM)")
        dlg.accept()
        return 1
    monkeypatch.setattr(page, "_exec_table_dialog", dialog)
    page.add_files([_paper(tmp_path)], ask=True)
    assert seen == [("r_cm_x", "markers", 1)]
    assert page.current_view().key == "r_cm_x"
    labels = [t.get_text() for t in page.figure.axes[0].get_legend().get_texts()]
    assert "Bäuerlein & Avila (JM)" in labels
    paper = page.sets[-1]
    assert paper.plots[0].y_scale == 0.5 and "1 curve on Horizontal CM amplitude" in paper.summary()


def test_cancel_puts_back_what_was_applied(page, tmp_path, monkeypatch):
    page.add_files([_paper(tmp_path)])                              # no dialog: on the plot of the tables
    paper = page.sets[0]
    assert paper.table_targets() == {"other"}

    def apply_then_cancel(dlg):
        dlg.target_box.setCurrentIndex(dlg.target_box.findData("r_phase"))
        dlg.apply()
        assert page.current_view().key == "r_phase"                 # drawn behind the dialog
        dlg.reject()
        return 0
    monkeypatch.setattr(page, "_exec_table_dialog", apply_then_cancel)
    assert not page.open_table_dialog(paper)
    assert paper.table_targets() == {"other"}


def test_curves_can_be_added_and_removed_in_the_dialog(page, tmp_path):
    from slosh.gui.table_dialog import TableDialog
    page.add_files([_paper(tmp_path, "t;a;b;c\n0;1;2;3\n1;2;3;4\n")])
    dlg = TableDialog(page.sets[0], "other", page)
    assert dlg.curves.rowCount() == 3                               # t is x: a, b, c on its right
    dlg._remove_curve()
    dlg._add_curve()
    dlg.curves.cellWidget(2, 2).setCurrentIndex(dlg.curves.cellWidget(2, 2).findData(3))   # an error column
    dlg.accept()
    specs = page.sets[0].plots[0].curves
    assert len(specs) == 3 and specs[2].err == 3


def test_export_data_and_load_it_back(page, tmp_path):
    page.add_folder(_results(tmp_path / "data"))
    page.select_view("r_cm_x")
    for suffix in (".csv", ".xlsx", ".dat"):
        out = page.export_data(tmp_path / f"exported{suffix}")
        assert out is not None and out.is_file()
        back = load_table(out)
        assert back.tables[0].columns[0].endswith(("Ω = f / f₁", "Ω_=_f_/_f₁"))
        np.testing.assert_allclose(back.tables[0].data[:, 1], [2.0, 2.5])
        assert back.tables[0].columns[2].endswith("error")
    page.select_view("s_cm_x")
    page.clear()
    assert page.export_data(tmp_path / "empty.csv") is None and not (tmp_path / "empty.csv").exists()


def test_files_that_cannot_be_loaded_are_reported(page, tmp_path):
    msgs = []
    page.message.connect(msgs.append)
    (tmp_path / "old.xls").write_bytes(b"0")
    (tmp_path / "words.csv").write_text("a;b\n")
    (tmp_path / "v.mp4").write_bytes(b"0")
    page.add_files([tmp_path / "old.xls", tmp_path / "words.csv", tmp_path / "v.mp4"], ask=True)
    assert page.sets == [] and msgs
    assert ".xlsx or .csv" in msgs[-1] and "no numbers" in msgs[-1] and "v.mp4" in msgs[-1]


def test_home_shows_spreadsheets_and_sends_them_to_results(tmp_path):
    from slosh.gui.preview import PLOTTABLE_KINDS, read_preview
    from slosh.gui.scan import classify
    from slosh.gui.tables import write_table
    x = write_table(tmp_path / "paper.xlsx", ["Omega", "X"], [np.array([0.9, 1.0]), np.array([1.0, 3.0])])
    e = classify(x)
    assert (e.kind, e.label, e.category) == ("table", "Spreadsheet (.xlsx)", "Results")
    assert e.kind in PLOTTABLE_KINDS
    pv = read_preview(e)
    assert "A: Omega | B: X" in pv["text"]
    assert ("slosh", "2 rows × 2 columns") in pv["fields"]          # the sheet written by Export data
    assert classify(_paper(tmp_path)).kind == "table"
