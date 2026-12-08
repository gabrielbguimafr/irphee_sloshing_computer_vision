"""Input checks: numbers only where numbers are expected, no injection
through names, paths or patterns, and the interface never blocks on bad input."""

import math
import os
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("tomlkit")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QLocale, QSettings  # noqa: E402
from PySide6.QtGui import QValidator  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QStyleOptionViewItem  # noqa: E402

from slosh.config import load_config  # noqa: E402
from slosh.gui.validators import (  # noqa: E402
    DECIMAL_RX, FREQ_RX, INT_RX, NAME_RX, DecimalSpinBox, NumericDelegate, esc, parse_number, regex_validator,
    safe_name)

EXAMPLE = Path(__file__).parents[1] / "configs" / "example_064_4000.toml"


@pytest.fixture(scope="module")
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def slot_errors(monkeypatch):
    """An exception inside a Qt slot is only printed: make it fail the test."""
    import sys
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *e: errors.append(e))
    yield
    assert not errors, errors[0][1]


# ------------------------------------------------------------------ strict numbers
@pytest.mark.parametrize("text, kind, value", [
    ("12", "int", 12), ("0", "int", 0), ("1.5", "float", 1.5), ("1,5", "float", 1.5), ("40", "float", 40.0),
    (" 7.25 ", "float", 7.25), (".5", "float", 0.5),
])
def test_parse_number_accepts(text, kind, value):
    assert parse_number(text, kind) == value


@pytest.mark.parametrize("text, kind", [
    ("abc", "float"), ("12a", "float"), ("nan", "float"), ("inf", "float"), ("1e5", "float"), ("1_000", "float"),
    ("-1", "float"), ("1.5", "int"), ("٣", "int"), ("1.2.3", "float"), ("<script>", "float"), ("0x10", "int"),
])
def test_parse_number_rejects(text, kind):
    with pytest.raises(ValueError):
        parse_number(text, kind, "t start")


def test_parse_number_range_and_optional():
    assert parse_number("", "int", required=False) is None
    with pytest.raises(ValueError, match="empty"):
        parse_number("", "float", "t start")
    with pytest.raises(ValueError, match="at least 1"):
        parse_number("0", "int", "x_min", lo=1)
    with pytest.raises(ValueError, match="too large"):
        parse_number("9" * 400, "float")


# ------------------------------------------------------------------ what can be typed
@pytest.mark.parametrize("pattern, text, ok", [
    (FREQ_RX, "0900", True), (FREQ_RX, "09", True), (FREQ_RX, "09a", False), (FREQ_RX, "09000", False),
    (FREQ_RX, "../x", False),
    (INT_RX, "1200", True), (INT_RX, "-3", False), (INT_RX, "12.5", False), (INT_RX, "abc", False),
    (DECIMAL_RX, "40.5", True), (DECIMAL_RX, "40,5", True), (DECIMAL_RX, "40.", True), (DECIMAL_RX, "1e3", False),
    (DECIMAL_RX, "4.0.1", False), (DECIMAL_RX, "nan", False),
    (NAME_RX, "064_4000 (série B)", True), (NAME_RX, "../../etc", False), (NAME_RX, "a/b", False),
    (NAME_RX, "<b>x</b>", False), (NAME_RX, 'a"b', False), (NAME_RX, "a\nb", False),
])
def test_validators(app, pattern, text, ok):
    state, *_ = regex_validator(pattern).validate(text, len(text))
    assert (state != QValidator.Invalid) is ok


def test_safe_name_cannot_climb_folders():
    for bad in ("../../etc", "..", "a/../../b", "x\\..\\y", " . "):
        s = safe_name(bad)
        assert "/" not in s and "\\" not in s and ".." not in s
    assert safe_name("064_4000 (série B)") == "064_4000 (série B)"


def test_delegate_editor_drops_letters(app):
    from PySide6.QtWidgets import QTableWidget
    t = QTableWidget(1, 1)
    e = NumericDelegate(DECIMAL_RX, t).createEditor(t.viewport(), QStyleOptionViewItem(), t.model().index(0, 0))
    QTest.keyClicks(e, "4a0,5x")
    assert e.text() == "40,5"
    e.clear()
    e.insert("abc")                                                # pasted text goes through the validator too
    assert e.text() == ""


def test_decimal_spin_box_takes_point_and_comma_in_any_language(app):
    old = QLocale()
    QLocale.setDefault(QLocale(QLocale.Portuguese, QLocale.Brazil))  # "." = thousands separator there
    try:
        s = DecimalSpinBox()
        s.setDecimals(6)
        s.setRange(0, 100)
        for typed in ("0.431034", "0,431034"):
            s.lineEdit().clear()
            QTest.keyClicks(s.lineEdit(), typed)
            s.interpretText()
            assert s.value() == pytest.approx(0.431034), typed
        s.lineEdit().selectAll()
        QTest.keyClicks(s.lineEdit(), "abc")
        s.interpretText()
        assert s.value() == pytest.approx(0.431034)                 # letters refused, value kept
        assert "." in s.text()
    finally:
        QLocale.setDefault(old)


def test_esc():
    assert esc('<img src="x">&') == "&lt;img src=&quot;x&quot;&gt;&amp;"


# ------------------------------------------------------------------ configuration files
def _write(tmp_path, old, new):
    text = EXAMPLE.read_text(encoding="utf-8")
    assert old in text
    p = tmp_path / "c.toml"
    p.write_text(text.replace(old, new, 1), encoding="utf-8")
    return p


@pytest.mark.parametrize("old, new, match", [
    ('"0900",', '"../../x",', "4-digit"),
    ('"0900",', '"09a0",', "4-digit"),
    ('"0905",', '"0900",', "twice"),
    ('figure_prefix = "064"', 'figure_prefix = "../../evil"', "figure_prefix"),
])
def test_config_rejects_unsafe_values(tmp_path, old, new, match):
    with pytest.raises(ValueError, match=match):
        load_config(_write(tmp_path, old, new))


def test_config_rejects_times_that_are_not_numbers(tmp_path):
    text = EXAMPLE.read_text(encoding="utf-8")
    import re
    m = re.search(r"t_start = \[([^,\]]+)", text)
    for bad, match in (("nan", "not a time"), ("inf", "not a time"), ('"40"', "not a time"), ("-5", "not a time")):
        p = tmp_path / "c.toml"
        p.write_text(text.replace(m.group(0), f"t_start = [{bad}", 1), encoding="utf-8")
        with pytest.raises(ValueError, match=match):
            load_config(p)


def test_video_pattern_is_not_a_format_string(tmp_path):
    p = _write(tmp_path, 'video = "../../0_64_por_cento/4000/064_4000_{freq}.mp4"',
               'video = "../v{0}/{freq.__class__}/a_{freq}.mp4"')
    cfg = load_config(p)
    assert cfg.runs[0].video.name == "a_0900.mp4"
    assert "{0}" in str(cfg.runs[0].video) and "{freq.__class__}" in str(cfg.runs[0].video)


def test_new_config_name_cannot_inject_toml():
    import tomlkit
    from slosh.gui.config_doc import ConfigDoc
    d = ConfigDoc.new('evil"\n[paths]\nvideo = "C:/x"')
    again = tomlkit.parse(tomlkit.dumps(d.doc))
    assert again["name"] == 'evil"\n[paths]\nvideo = "C:/x"' and again["paths"]["video"] == ""


# ------------------------------------------------------------------ Configuration page
@pytest.fixture
def page(app, tmp_path, monkeypatch):
    ini = str(tmp_path / "cfg.ini")
    monkeypatch.setattr("slosh.gui.processing._settings", lambda: QSettings(ini, QSettings.IniFormat))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.Ok)
    from slosh.gui.configuration import ConfigurationPage
    p = ConfigurationPage()
    yield p
    p._confirm_discard = lambda: True


def _series(tmp_path):
    (tmp_path / "videos").mkdir()
    (tmp_path / "videos" / "t_0900.mp4").write_bytes(b"0")
    cfg = tmp_path / "configs" / "t.toml"
    cfg.parent.mkdir()
    cfg.write_text(EXAMPLE.read_text(encoding="utf-8").replace(
        'video = "../../0_64_por_cento/4000/064_4000_{freq}.mp4"', 'video = "../videos/t_{freq}.mp4"'),
        encoding="utf-8")
    return cfg


@pytest.mark.parametrize("col, text, msg", [
    (2, "abc", "number"), (2, "nan", "number"), (3, "1e9", "number"), (4, "12.5", "whole number"),
    (5, "0", "at least 1"), (0, "09a0", "4 digits"),
])
def test_runs_with_bad_numbers_are_not_saved_and_nothing_blocks(page, tmp_path, col, text, msg):
    cfg = _series(tmp_path)
    page.open(cfg)
    before = cfg.read_text(encoding="utf-8")
    page.runs.item(1, col).setText(text)                  # as if loaded from a file: the cell holds the text
    if col == 5:
        page.runs.item(1, 6).setText("900")
    assert not page.save()
    assert msg in page.status.text() and "row 2" in page.status.text()
    assert cfg.read_text(encoding="utf-8") == before


def test_runs_cells_and_name_refuse_letters_while_typing(page, tmp_path):
    page.open(_series(tmp_path))
    for col, typed, kept in ((0, "09x05", "0905"), (2, "4a5,5", "45,5"), (4, "8o0", "80")):
        idx = page.runs.model().index(0, col)
        e = page.runs.itemDelegateForColumn(col).createEditor(page.runs.viewport(), QStyleOptionViewItem(), idx)
        QTest.keyClicks(e, typed)
        assert e.text() == kept
    page.name_edit.clear()
    QTest.keyClicks(page.name_edit, "a/b<c>")
    assert page.name_edit.text() == "abc"


def test_comma_decimal_in_runs_is_saved_as_a_number(page, tmp_path):
    cfg = _series(tmp_path)
    page.open(cfg)
    page.runs.item(0, 2).setText("40,5")
    assert page.save()
    assert load_config(cfg).runs[0].t_start == 40.5
    assert math.isfinite(load_config(cfg).runs[0].t_end)


def test_save_lists_every_problem_at_once(page, tmp_path, monkeypatch):
    """Before: "Runs, row 1: 0900: t start is empty" and nothing more; fixing it
    revealed the next problem. Now one Save lists all of them (each bad row and
    cell, and what the loader finds in the rest of the form), in a window that can
    be closed; the status line gives the count and the first one."""
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, _t, text, *a, **k: shown.append(text) or QMessageBox.Ok)
    cfg = _series(tmp_path)
    page.open(cfg)
    before = cfg.read_text(encoding="utf-8")
    page.runs.item(0, 2).setText("")                       # row 1: no t start
    page.runs.item(1, 3).setText("")                       # row 2: no t end ...
    page.runs.item(1, 4).setText("12.5")                   # ... and a bad y_max_search
    page.runs.item(2, 0).setText(page.runs.item(0, 0).text())   # row 3: frequency of row 1 again
    page.runs.item(0, 2).setText("")
    page.figures_edit.setText("")                          # (empty figures folder = the data folder: fine)
    page.name_edit.setText("ok")
    page.scale_from_box.setCurrentIndex(page.scale_from_box.findData("dots"))   # found by the loader:
    page.dots_check.setChecked(False)                                           # no dot distance
    assert not page.save()
    st = page.status.text()
    assert "problems" in st and "row 1" in st and "t start is empty" in st
    listed = page.problems_dialog.text.toPlainText()
    for part in ("row 1", "t start is empty", "row 2", "t end is empty", "whole number", "dots_distance_mm"):
        assert part in listed, (part, listed)
    assert not shown                                   # no message box: the window can be closed
    page.problems_dialog.close()
    assert cfg.read_text(encoding="utf-8") == before
