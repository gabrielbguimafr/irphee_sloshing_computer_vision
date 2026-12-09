"""Tables from other programs: ``.dat`` / ``.txt``, ``.csv`` and Excel ``.xlsx`` (no Qt).

Used by the Results page to plot data from elsewhere (a paper, MATLAB, a
spreadsheet, theory) together with the slosh results, and to export what a
plot shows so it can be read by other programs (and back).

Reading
-------
* ``.dat`` / ``.txt``: columns separated by spaces or tabs (or ``;``);
  lines starting with ``%`` or ``#`` are comments, the last one before the
  numbers may hold the column names (MATLAB habit).
* ``.csv``: the separator is detected (``,`` ``;`` or tab). A spreadsheet
  saved with a Portuguese/French/German locale writes ``;`` and a decimal
  comma (``0,9``): both are understood.
* ``.xlsx`` / ``.xlsm``: every sheet with numbers becomes a table. Read
  with the standard library only (the file is a zip of XML parts): cell
  values as Excel last saved them (formulas give their result). The old
  binary ``.xls`` is not read: save it as ``.xlsx`` or ``.csv``.

Rows above the first row with numbers are titles; the last of them that has
text gives the column names. Rows without any number further down (notes,
blank lines) are skipped. Side-by-side blocks of different lengths are fine:
missing cells are NaN, and each curve only keeps the rows where its x and y
are both numbers.

Writing (:func:`write_table`): ``.csv`` (comma, decimal point, UTF-8 — read
by MATLAB, Python, Origin, and Excel through *Data → From Text/CSV*),
``.xlsx`` (opens in Excel with any locale), ``.dat`` (spaces, MATLAB
``load``-able, NaN where a column is shorter).
"""

from __future__ import annotations

from ..i18n import tr

import csv
import io
import math
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

import numpy as np

TABLE_EXT = (".dat", ".txt", ".csv", ".xlsx", ".xlsm")
MAX_XLSX_BYTES = 200 * 1024 * 1024        # uncompressed sheet parts read at most (a zip bomb stops here)
_COMMENT = ("%", "#")
_NUM = re.compile(r"[+-]?(\d+([.,]\d*)?|[.,]\d+)([eE][+-]?\d+)?")
# column names that are usually the x of a curve (Ω, frequency, time)
_X_NAME = re.compile(r"^\s*(Ω|ω|omega|w\s*/\s*w|f\s*/\s*f|freq|frequency|frequência|frequencia|t|time|tempo|"
                     r"t\s*\(s\))\b", re.IGNORECASE)
_ERR_NAME = re.compile(r"(err|erro|std|σ|sigma|unc|incert|±|\+/-)", re.IGNORECASE)


class TableError(ValueError):
    """The file cannot be read as a table (message for the user)."""


@dataclass
class Table:
    name: str                      # file name, or "file.xlsx [Sheet1]"
    columns: list[str]             # one name per column ("B: X paper", "2: omega")
    data: np.ndarray               # rows × columns, float (NaN = empty / text)
    source: Path
    sheet: str = ""
    skipped: int = 0               # rows without numbers below the data start

    @property
    def numeric(self) -> list[int]:
        """Columns that have at least one number."""
        return [j for j in range(self.data.shape[1]) if np.isfinite(self.data[:, j]).any()]


# =========================================================================
# cells → table
# =========================================================================
def _number(cell, decimal_comma: bool) -> float:
    if cell is None:
        return math.nan
    if isinstance(cell, (int, float)) and not isinstance(cell, bool):
        return float(cell)
    s = str(cell).strip().strip('"').strip()
    if not s:
        return math.nan
    try:
        return float(s)
    except ValueError:
        pass
    if decimal_comma and _NUM.fullmatch(s):
        try:
            return float(s.replace(",", "."))
        except ValueError:
            return math.nan
    return math.nan


def _is_text(cell) -> bool:
    return cell is not None and not isinstance(cell, (int, float)) and str(cell).strip() != ""


def _col_letter(j: int) -> str:
    s = ""
    j += 1
    while j:
        j, r = divmod(j - 1, 26)
        s = chr(65 + r) + s
    return s


def table_from_rows(rows: list[list], name: str, source: Path, sheet: str = "", letters: bool = False,
                    decimal_comma: bool = True, comment_names: list[str] | None = None) -> Table | None:
    """The block of numbers of ``rows`` (cells: str, float or None). None: no numbers."""
    width = max((len(r) for r in rows), default=0)
    if not width:
        return None
    nums = [[_number(c, decimal_comma) for c in r] + [math.nan] * (width - len(r)) for r in rows]
    has = [any(math.isfinite(v) for v in r) for r in nums]
    if not any(has):
        return None
    d0 = has.index(True)
    header = None
    for r in range(d0 - 1, -1, -1):                       # the closest row above with text
        if any(_is_text(c) for c in rows[r]):
            header = rows[r]
            break
    data_rows = [nums[r] for r in range(d0, len(rows)) if has[r]]
    skipped = sum(1 for r in range(d0, len(rows)) if not has[r] and any(str(c or "").strip() for c in rows[r]))
    data = np.array(data_rows, float)
    keep = [j for j in range(width) if np.isfinite(data[:, j]).any() or
            (header is not None and j < len(header) and _is_text(header[j]))]
    names = []
    for j in range(width):
        h = str(header[j]).strip() if header is not None and j < len(header) and _is_text(header[j]) else ""
        if not h and comment_names and len(comment_names) == width:
            h = comment_names[j]
        tag = _col_letter(j) if letters else str(j + 1)
        names.append(f"{tag}: {h}" if h else (tr("column {tag}").format(tag=tag)))
    keep = keep or list(range(width))
    return Table(name, [names[j] for j in keep], data[:, keep], Path(source), sheet, skipped)


# =========================================================================
# text files
# =========================================================================
def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _split_lines(text: str, suffix: str) -> tuple[list[list], list[str] | None, bool]:
    """Rows of cells, the names of the last comment line, decimal comma allowed."""
    lines = text.splitlines()
    comments, body = [], []
    for ln in lines:
        s = ln.strip()
        if not s:
            body.append("")
            continue
        if s.startswith(_COMMENT) and not body:
            comments.append(s.lstrip("%#").strip())
            continue
        if s.startswith(_COMMENT):
            continue
        body.append(ln)
    sample = [ln for ln in body if ln.strip()][:50]
    if suffix == ".csv":
        counts = {d: sum(ln.count(d) for ln in sample) for d in (";", "\t", ",")}
        delim = ";" if counts[";"] else "\t" if counts["\t"] else "," if counts[","] else None
    else:
        delim = ";" if any(";" in ln for ln in sample) else None    # .dat / .txt: spaces or tabs
    if delim is None:
        rows = [ln.split() for ln in body]
    else:
        rows = [r for r in csv.reader(io.StringIO("\n".join(body)), delimiter=delim)]
    names = None
    if comments:
        last = comments[-1]
        names = [p for p in (re.split(r"[;\t,]", last) if re.search(r"[;\t,]", last) else last.split()) if p.strip()]
        if any(math.isfinite(_number(n, True)) for n in names):         # a comment of numbers: not names
            names = None
    return rows, names, delim != ","


def read_text_table(path: Path) -> Table:
    path = Path(path)
    rows, names, dec_comma = _split_lines(_decode(path.read_bytes()), path.suffix.lower())
    t = table_from_rows(rows, path.name, path, decimal_comma=dec_comma, comment_names=names)
    if t is None:
        raise TableError(tr("{name}: no numbers found").format(name=path.name))
    return t


# =========================================================================
# xlsx (standard library)
# =========================================================================
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(el, name):
    return [c for c in el if _local(c.tag) == name]


def _cell_ref(ref: str) -> tuple[int, int]:
    m = re.match(r"([A-Z]+)(\d+)", ref or "")
    if not m:
        return -1, -1
    col = 0
    for ch in m.group(1):
        col = col * 26 + ord(ch) - 64
    return int(m.group(2)) - 1, col - 1


def _text_of(el) -> str:
    return "".join(t.text or "" for t in el.iter() if _local(t.tag) == "t")


def xlsx_sheets(path: Path) -> list[tuple[str, list[list]]]:
    """(sheet name, rows of cells) of every worksheet, in the order of the workbook."""
    path = Path(path)
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile as e:
        raise TableError(tr("{name}: not an Excel .xlsx file ({e})").format(name=path.name, e=e)) from None
    with z:
        names = set(z.namelist())
        total = sum(i.file_size for i in z.infolist() if i.filename.startswith("xl/"))
        if total > MAX_XLSX_BYTES:
            raise TableError(tr("{name}: too large to read here ({v:.0f} MB of sheets); save the data as .csv").format(name=path.name, v=total / 1e6))

        def xml(part):
            return ET.fromstring(z.read(part))

        if "xl/workbook.xml" not in names:
            raise TableError(tr("{name}: no workbook inside (is it an .xlsx file?)").format(name=path.name))
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            shared = [_text_of(si) for si in _children(xml("xl/sharedStrings.xml"), "si")]
        rels = {}
        if "xl/_rels/workbook.xml.rels" in names:
            for r in xml("xl/_rels/workbook.xml.rels"):
                tgt = r.get("Target", "")
                tgt = tgt.lstrip("/") if tgt.startswith("/") else "xl/" + tgt
                rels[r.get("Id")] = tgt
        wb = xml("xl/workbook.xml")
        out = []
        sheets = next((s for s in wb if _local(s.tag) == "sheets"), [])
        for k, s in enumerate(_children(sheets, "sheet")):
            rid = next((v for a, v in s.attrib.items() if _local(a) == "id"), None)
            part = rels.get(rid) or f"xl/worksheets/sheet{k + 1}.xml"
            if part not in names:
                continue
            out.append((s.get("name", f"Sheet{k + 1}"), _sheet_rows(xml(part), shared)))
        return out


def _sheet_rows(root, shared: list[str]) -> list[list]:
    cells: dict[int, dict[int, object]] = {}
    for el in root.iter():
        if _local(el.tag) != "c":
            continue
        r, c = _cell_ref(el.get("r", ""))
        if r < 0:
            continue
        t = el.get("t", "n")
        v = next((x.text for x in el if _local(x.tag) == "v"), None)
        if t == "s":
            try:
                val = shared[int(v)]
            except (TypeError, ValueError, IndexError):
                val = None
        elif t == "inlineStr":
            val = _text_of(el)
        elif t in ("str", "e"):
            val = v
        elif t == "b":
            val = None
        else:
            try:
                val = float(v) if v is not None else None
            except ValueError:
                val = v
        cells.setdefault(r, {})[c] = val
    if not cells:
        return []
    n_rows = max(cells) + 1
    width = max(max(row) for row in cells.values()) + 1
    return [[cells.get(r, {}).get(c) for c in range(width)] for r in range(n_rows)]


def read_xlsx(path: Path) -> list[Table]:
    path = Path(path)
    out = []
    for name, rows in xlsx_sheets(path):
        t = table_from_rows(rows, f"{path.name} [{name}]", path, sheet=name, letters=True, decimal_comma=False)
        if t is not None:
            out.append(t)
    if not out:
        raise TableError(tr("{name}: no sheet has numbers").format(name=path.name))
    return out


def read_table(path: Path) -> list[Table]:
    """The tables of a file (one, or one per sheet of a workbook)."""
    path = Path(path)
    suf = path.suffix.lower()
    if suf == ".xls":
        raise TableError(tr("{name}: the old Excel format (.xls) is not read — save it as .xlsx or .csv").format(name=path.name))
    if suf in (".xlsx", ".xlsm"):
        return read_xlsx(path)
    if suf in (".dat", ".txt", ".csv"):
        return [read_text_table(path)]
    raise TableError(tr("{name}: not a table (.dat, .txt, .csv or .xlsx)").format(name=path.name))


# =========================================================================
# which columns make the curves (a first guess, changed in the dialog)
# =========================================================================
@dataclass
class CurveSpec:
    x: int
    y: int
    err: int | None = None
    label: str = ""                # legend ("" = automatic)


@dataclass
class TablePlot:
    """How a table is plotted: its curves and on which plot of the Results page."""

    curves: list[CurveSpec] = field(default_factory=list)
    target: str = "other"          # key of a Results view ("other" = the plot of the tables)
    style: str = "markers"         # "markers" | "line" | "both"
    x_scale: float = 1.0
    y_scale: float = 1.0


def _bare(name: str) -> str:
    return name.split(":", 1)[1].strip() if ":" in name else ""


def guess_curves(t: Table) -> list[CurveSpec]:
    """x-like columns (Ω, frequency, time…) each take the numeric columns on
    their right up to the next x-like one: side-by-side blocks become one
    curve each. Without such names: the first column against the second."""
    num = t.numeric
    if len(num) == 1:
        return [CurveSpec(-1, num[0])]                     # -1: the row number
    xs = [j for j in num if _X_NAME.match(_bare(t.columns[j]))]
    if not xs:
        return [CurveSpec(num[0], num[1])] if len(num) >= 2 else []
    out = []
    for k, x in enumerate(xs):
        stop = xs[k + 1] if k + 1 < len(xs) else t.data.shape[1]
        ys = [j for j in num if x < j < stop]
        errs = [j for j in ys if _ERR_NAME.search(_bare(t.columns[j]))]
        main = [j for j in ys if j not in errs]
        for y in main:
            err = errs[0] if len(main) == 1 and len(errs) == 1 else None
            out.append(CurveSpec(x, y, err))
    if not out:
        out = [CurveSpec(num[0], num[1])]
    return out


def curve_data(t: Table, spec: CurveSpec, x_scale=1.0, y_scale=1.0):
    """(x, y, err) of a curve: rows where x and y are numbers, sorted as in the file."""
    n = t.data.shape[0]
    x = np.arange(1, n + 1, dtype=float) if spec.x < 0 else t.data[:, spec.x]
    y = t.data[:, spec.y]
    ok = np.isfinite(x) & np.isfinite(y)
    err = t.data[ok, spec.err] * abs(y_scale) if spec.err is not None and spec.err < t.data.shape[1] else None
    return x[ok] * x_scale, y[ok] * y_scale, err


# =========================================================================
# writing
# =========================================================================
def write_table(path: Path, names: list[str], columns: list[np.ndarray]) -> Path:
    """Columns (possibly of different lengths) to ``.csv``, ``.xlsx`` or ``.dat``."""
    path = Path(path)
    suf = path.suffix.lower()
    n = max((len(c) for c in columns), default=0)

    def cell(j, i):
        c = columns[j]
        return float(c[i]) if i < len(c) and np.isfinite(c[i]) else None

    if suf == ".csv":
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(names)
            for i in range(n):
                w.writerow(["" if cell(j, i) is None else repr(cell(j, i)) for j in range(len(columns))])
    elif suf == ".dat":
        with open(path, "w", encoding="utf-8") as f:
            f.write("% " + "\t".join(n_.replace(" ", "_") for n_ in names) + "\n")
            for i in range(n):
                f.write(" ".join("NaN" if cell(j, i) is None else f"{cell(j, i):.10g}"
                                 for j in range(len(columns))) + "\n")
    elif suf == ".xlsx":
        _write_xlsx(path, names, [[cell(j, i) for j in range(len(columns))] for i in range(n)])
    else:
        raise TableError(tr("{name}: write .csv, .xlsx or .dat").format(name=path.name))
    return path


def _write_xlsx(path: Path, names: list[str], rows: list[list]) -> None:
    """A minimal workbook: one sheet, the names in row 1, numbers below."""
    def row_xml(r, cells, text):
        out = [f'<row r="{r}">']
        for j, v in enumerate(cells):
            ref = f"{_col_letter(j)}{r}"
            if v is None:
                continue
            if text:
                out.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(v))}</t></is></c>')
            else:
                out.append(f'<c r="{ref}"><v>{repr(float(v))}</v></c>')
        out.append("</row>")
        return "".join(out)

    sheet = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>',
             row_xml(1, names, True)]
    sheet += [row_xml(i + 2, r, False) for i, r in enumerate(rows)]
    sheet.append("</sheetData></worksheet>")
    parts = {
        "[Content_Types].xml":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '</Types>',
        "_rels/.rels":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="slosh" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            'Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": "".join(sheet),
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(name, text)
