"""Results page (Qt offscreen): loading, overlay, hover read-out, peaks, export."""

import os

import numpy as np
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from slosh.matlab_compat import save_ascii  # noqa: E402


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
    app.processEvents()
    yield p
    p.close()


def _results(folder, freqs=("0960", "0970"), phase=-40.0):
    folder.mkdir(parents=True, exist_ok=True)
    om = [int(f) / 1000 for f in freqs]
    save_ascii(folder / "response_phase.dat", np.column_stack([om, [phase] * len(om), [1.0] * len(om)]))
    for f in freqs:
        t = np.arange(1, 601) / 60
        save_ascii(folder / f"cm_x_{f}.dat", np.column_stack([t, 20 * np.sin(2 * np.pi * 1.2 * t)]))
    return folder


def _hover(app, page, x, y):
    from matplotlib.backend_bases import MouseEvent

    ax = page.figure.axes[0]
    px, py = ax.transData.transform((x, y))
    MouseEvent("motion_notify_event", page.canvas, px + 2, py + 2)._process()
    app.processEvents()
    return page.readout.text()


def test_empty_page_explains_what_to_do(page):
    assert page.sets == []
    texts = [t.get_text() for t in page.figure.axes[0].texts]
    assert any("No data loaded" in t for t in texts)
    assert not page.clear_button.isEnabled()


def test_load_overlay_hover_and_clear(app, page, tmp_path):
    a = _results(tmp_path / "A")
    b = _results(tmp_path / "B", freqs=("0960",), phase=-60.0)
    page.add_folder(a)
    page.add_files([b / "response_phase.dat"])
    assert len(page.sets) == 2 and page.current_view().key == "r_phase"
    ax = page.figure.axes[0]
    legend = [t.get_text() for t in ax.get_legend().get_texts()]
    assert legend == [page.sets[0].label, page.sets[1].label]       # overlay of the two sets

    text = _hover(app, page, 0.96, -60.0)
    assert "Ω = 0.960" in text and "Δφ = -60°" in text and "± 1" in text

    # time series: tick both frequencies, peaks on
    page.select_view("s_cm_x")
    assert page.items_box.isVisibleTo(page)
    page._check_items(True)
    page.peaks_box.setChecked(True)
    assert page.selected_items() == ["0960", "0970"]
    assert "maxima" in page.stats_label.text()
    text = _hover(app, page, 0.2083, 20.0)               # first maximum of the sine (t = 1/(4·1.2))
    assert "maximum" in text and "t = 0.2" in text
    page.align_box.setChecked(True)                       # every curve starts at t = 0
    assert page.figure.axes[0].lines[0].get_xdata()[0] == 0.0
    page.align_box.setChecked(False)

    # hiding a set
    page.set_list.item(0).setCheckState(Qt.Unchecked)
    assert not page.sets[0].visible

    page.clear()
    assert page.sets == [] and page.set_list.count() == 0


def test_reload_after_processing_shows_new_frequency(app, page, tmp_path):
    out = _results(tmp_path / "out", freqs=("0960",))
    page.reload_folder(out, "exp (out)", "0960")          # what the Processing page calls
    assert page.sets[0].label == "exp (out)"
    _results(out, freqs=("0960", "0980"))                  # a second video finished
    page.reload_folder(out, "exp (out)", "0980")
    assert len(page.sets) == 1
    assert page.sets[0].freqs("cm_x") == ["0960", "0980"]
    (line,) = [ln for ln in page.figure.axes[0].lines if ln.get_marker() == "o"][:1]
    assert len(line.get_xdata()) == 2


def test_folder_without_dat_adds_its_subfolders(page, tmp_path):
    _results(tmp_path / "exp" / "dados_python")
    _results(tmp_path / "exp" / "dados_brutos")
    (tmp_path / "exp" / "video.mp4").write_bytes(b"0")
    page.add_folder(tmp_path / "exp")
    assert sorted(s.source.name for s in page.sets) == ["dados_brutos", "dados_python"]


def test_save_figure_white(page, tmp_path, monkeypatch):
    page.add_folder(_results(tmp_path / "A"))
    target = tmp_path / "fig.png"
    ini = str(tmp_path / "s.ini")
    monkeypatch.setattr("slosh.gui.figure_export._settings", lambda: QSettings(ini, QSettings.IniFormat))
    monkeypatch.setattr("slosh.gui.results.QFileDialog.getSaveFileName", lambda *a, **k: (str(target), ""))
    monkeypatch.setattr(page, "_exec_export_dialog", lambda dlg: 1)        # Save with the preset shown
    page._save_figure()
    assert target.is_file() and target.stat().st_size > 5000


def test_processing_results_reach_the_results_page(app, tmp_path, monkeypatch):
    ini = str(tmp_path / "cfg.ini")
    f = lambda: QSettings(ini, QSettings.IniFormat)  # noqa: E731
    for mod in ("home", "theme", "processing"):
        monkeypatch.setattr(f"slosh.gui.{mod}._settings", f)
    from slosh.gui.main_window import MainWindow

    w = MainWindow()
    out = _results(tmp_path / "out", freqs=("0960",))
    w.processing.results_saved.emit(out, "exp", "0960")
    assert len(w.results.sets) == 1 and w.results.sets[0].label == "exp (out)"
    w.processing.show_results_requested.emit()
    assert w.pages.currentWidget() is w.results
    # Home: "Show in Results" on a .dat file
    w.home.show_in_results.emit(out / "cm_x_0960.dat")
    assert len(w.results.sets) == 2
    w.close()


def test_plot_chooser(app, page, tmp_path):
    """The kinds of plot as buttons, their plots in the list, ◀ / ▶, and the plot last shown per kind."""
    a = _results(tmp_path / "A")
    save_ascii(a / "response_cm_x.dat", np.column_stack([[0.96, 0.97], [3.0, 4.0], [0.1, 0.1]]))
    page.add_folder(a)
    assert page.chooser.isVisibleTo(page)
    g = page.group_buttons
    assert g["response"].isChecked() and g["series"].isEnabled()
    assert not g["other"].isEnabled()                                     # no table loaded: greyed out
    keys = [page.view_box.itemData(i) for i in range(page.view_box.count())]
    assert keys == [v.key for v in __import__("slosh.gui.results_data", fromlist=["VIEWS"]).VIEWS
                    if v.group == "response"]                             # only this kind in the list
    page.select_view("r_phase")
    assert not page.prev_button.isEnabled() and page.next_button.isEnabled()
    page.next_button.click()
    assert page.current_view().key == "r_cm_x"                            # the next plot that has data
    assert not page.next_button.isEnabled()                               # the rest have no data here
    page.prev_button.click()
    assert page.current_view().key == "r_phase"
    page.next_button.click()

    g["series"].click()
    assert page.current_view().key == "s_cm_x" and g["series"].isChecked() and not g["response"].isChecked()
    assert page.items_box.isVisibleTo(page)
    g["response"].click()
    assert page.current_view().key == "r_cm_x"                            # the plot last shown of that kind
    page.select_view("s_cm_x")                                            # from code: the kind follows
    assert g["series"].isChecked() and page.view_box.currentData() == "s_cm_x"
