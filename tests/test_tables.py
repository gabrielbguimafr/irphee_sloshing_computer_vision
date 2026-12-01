"""Tables from elsewhere: .dat / .txt, .csv, .xlsx — reading, first guess of the curves, writing."""

import zipfile

import numpy as np
import pytest

from slosh.gui.tables import (
    CurveSpec,
    TableError,
    curve_data,
    guess_curves,
    read_table,
    write_table,
)


def _xlsx(path, sheets):
    """A workbook as Excel writes it: shared strings, a title row, numbers, several sheets.
    ``sheets``: {name: [[cell, …], …]} with str (shared string) / float / None."""
    shared, idx = [], {}
    sheet_xml = {}
    for k, (name, rows) in enumerate(sheets.items()):
        out = []
        for r, row in enumerate(rows):
            cells = []
            for c, v in enumerate(row):
                ref = f"{chr(65 + c)}{r + 1}"
                if v is None:
                    continue
                if isinstance(v, str):
                    if v not in idx:
                        idx[v] = len(shared)
                        shared.append(v)
                    cells.append(f'<c r="{ref}" t="s" s="1"><v>{idx[v]}</v></c>')
                else:
                    cells.append(f'<c r="{ref}" s="2"><f>A1*1</f><v>{v!r}</v></c>')     # a formula and its value
            out.append(f'<row r="{r + 1}">{"".join(cells)}</row>')
        sheet_xml[k] = ('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                        f'<sheetData>{"".join(out)}</sheetData></worksheet>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rns = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", f"<workbook {ns} {rns}><sheets>" + "".join(
            f'<sheet name="{n}" sheetId="{k + 1}" r:id="rId{k + 1}"/>' for k, n in enumerate(sheets)) +
            "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(
                       f'<Relationship Id="rId{k + 1}" Type="ws" Target="worksheets/sheet{k + 1}.xml"/>'
                       for k in range(len(sheets))) + "</Relationships>")
        z.writestr("xl/sharedStrings.xml", f"<sst {ns}>" + "".join(
            f"<si><r><t>{s[:2]}</t></r><r><t>{s[2:]}</t></r></si>" for s in shared) + "</sst>")   # rich text
        for k, x in sheet_xml.items():
            z.writestr(f"xl/worksheets/sheet{k + 1}.xml", x)
    return path


def test_csv_of_a_portuguese_excel(tmp_path):
    p = tmp_path / "comparativo.csv"
    p.write_bytes("Dados do paper\nOmega;X paper (%);Omega;X exp;erro\n0,9;1,2;0,95;2,5;0,1\n"
                  "1,0;3,4;1,0;4,1;0,2\n;;1,05;3,0;0,1\nfim da tabela\n".encode("cp1252"))
    t, = read_table(p)
    assert t.columns == ["1: Omega", "2: X paper (%)", "3: Omega", "4: X exp", "5: erro"]
    assert t.data.shape == (3, 5) and t.skipped == 1
    np.testing.assert_allclose(t.data[:, 3], [2.5, 4.1, 3.0])
    # side-by-side blocks: each x takes the columns on its right; "erro" is the error bar of X exp
    assert guess_curves(t) == [CurveSpec(0, 1), CurveSpec(2, 3, 4)]
    x, y, err = curve_data(t, CurveSpec(0, 1))
    np.testing.assert_allclose(x, [0.9, 1.0])                      # the empty row of the paper block is left out


def test_csv_with_commas_and_a_dat_of_matlab(tmp_path):
    p = tmp_path / "a.csv"
    p.write_text("time,cm\n0,1.5\n0.1,2.5\n", encoding="utf-8")
    t, = read_table(p)
    assert t.columns == ["1: time", "2: cm"] and guess_curves(t) == [CurveSpec(0, 1)]
    d = tmp_path / "b.dat"
    d.write_text("% omega X_hat\n0.9 1.2\n1.0 3.4\n", encoding="utf-8")
    t, = read_table(d)
    assert t.columns == ["1: omega", "2: X_hat"]
    one = tmp_path / "c.txt"
    one.write_text("5\n6\n7\n", encoding="utf-8")
    t, = read_table(one)
    assert guess_curves(t) == [CurveSpec(-1, 0)]                    # one column: against the row number
    np.testing.assert_allclose(curve_data(t, CurveSpec(-1, 0))[0], [1, 2, 3])


def test_xlsx_with_titles_shared_strings_and_sheets(tmp_path):
    p = _xlsx(tmp_path / "Comparative Data.xlsx", {
        "Paper": [["Comparative data"], [None], ["f/f1", "X (%)"], [0.9, 1.2], [1.0, 3.4]],
        "Notes": [["only text here"]],
        "Exp": [[None, "Omega", "X"], [None, 0.95, 2.5]],
    })
    tables = read_table(p)
    assert [t.sheet for t in tables] == ["Paper", "Exp"]           # a sheet without numbers is left out
    paper = tables[0]
    assert paper.name == "Comparative Data.xlsx [Paper]" and paper.columns == ["A: f/f1", "B: X (%)"]
    np.testing.assert_allclose(paper.data, [[0.9, 1.2], [1.0, 3.4]])
    assert tables[1].columns == ["B: Omega", "C: X"]               # Excel letters: the column of the sheet


def test_files_that_are_not_tables(tmp_path):
    (tmp_path / "old.xls").write_bytes(b"\xd0\xcf\x11\xe0")
    with pytest.raises(TableError, match="save it as .xlsx or .csv"):
        read_table(tmp_path / "old.xls")
    (tmp_path / "bad.xlsx").write_text("not a zip")
    with pytest.raises(TableError, match="not an Excel"):
        read_table(tmp_path / "bad.xlsx")
    (tmp_path / "words.csv").write_text("a;b\nc;d\n")
    with pytest.raises(TableError, match="no numbers"):
        read_table(tmp_path / "words.csv")


@pytest.mark.parametrize("suffix", [".csv", ".xlsx", ".dat"])
def test_written_tables_are_read_back(tmp_path, suffix):
    names = ["exp: Ω", "exp: X̂ (%)", "paper: Ω"]
    cols = [np.array([0.9, 0.95, 1.0]), np.array([1.1, np.nan, 3.3]), np.array([0.5])]
    t, = read_table(write_table(tmp_path / f"out{suffix}", names, cols))
    assert t.data.shape == (3, 3)
    np.testing.assert_allclose(t.data[:, 0], cols[0])
    assert np.isnan(t.data[1, 1]) and np.isnan(t.data[2, 2])        # shorter / empty cells stay empty
    if suffix != ".dat":                                            # .dat: spaces become _ in the header
        assert [c.split(": ", 1)[1] for c in t.columns] == names
