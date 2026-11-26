"""MATLAB parameter blocks (BLOCK 0 of COD_IRPHE_V12.m) -> slosh configuration.

The IRPHE series keep their parameters as MATLAB assignments in text files
("064 1150 DADOS.txt"…), copied into the top of the V12 script:

    MODO_FILTRO = 'M_zero_cross';
    h_agua_mm   = 115;
    y_min = 1700;  y_max = 2583;
    x_dot_min = x_min;
    freq = {'0960','0970',...
            '1080'};
    t_inicio = [ 10, 20, ... ];

:func:`parse_matlab_params` reads such a text (strings, numbers, cell arrays,
numeric arrays, ``...`` continuations, ``%`` comments, references to names
already read). :func:`params_to_values` maps the names to the sections of a
slosh ``.toml`` and says what could not be filled. The files are not uniform
(some lack the depth or the filter), so nothing is guessed silently: what is
missing is reported, and the caller may give hints (depth from the folder
name, the experiment folder for the videos and the MATLAB calibration).
"""

from __future__ import annotations

import re
from pathlib import Path

# MATLAB name -> (section, key) of the slosh configuration
MAPPING = {
    "MODO_FILTRO": ("detection", "filter_mode"),
    "margem_parede_px": ("detection", "wall_margin_px"),
    "y_max_busca_roi": ("detection", "y_max_search"),
    "janela_busca": ("detection", "search_window"),
    "USAR_REALCE_DOT": ("detection", "dot_enhance"),
    "w_tanque_mm": ("tank", "width_mm"),
    "h_agua_mm": ("tank", "water_depth_mm"),
    "y_min": ("roi", "y_min"), "y_max": ("roi", "y_max"), "x_min": ("roi", "x_min"), "x_max": ("roi", "x_max"),
    "y_dot_min": ("roi_dots", "y_min"), "y_dot_max": ("roi_dots", "y_max"),
    "x_dot_min": ("roi_dots", "x_min"), "x_dot_max": ("roi_dots", "x_max"),
    "freq": ("runs", "freq"), "t_inicio": ("runs", "t_start"), "t_final": ("runs", "t_end"),
}
# read but only reported (the calibration provides them in slosh)
INFO_ONLY = {"offset_L_default": "left wall offset (px) — slosh takes it from the calibration",
             "offset_R_default": "right wall offset (px) — slosh takes it from the calibration",
             "METODO_DOTS": "dot method — slosh uses templates, with blobs as fallback"}
REQUIRED = [("tank", "water_depth_mm"), ("roi", "y_min"), ("roi", "y_max"), ("roi", "x_min"), ("roi", "x_max"),
            ("roi_dots", "y_min"), ("roi_dots", "y_max"), ("runs", "freq")]

_ASSIGN = re.compile(r"^\s*([A-Za-z_]\w*)\s*=\s*(.+)$")


def _strip_comment(line: str) -> str:
    out, quote = [], False
    for ch in line:
        if ch == "'":
            quote = not quote
        if ch == "%" and not quote:
            break
        out.append(ch)
    return "".join(out)


def _statements(text: str) -> list[str]:
    """Joins ``...`` continuations and splits ``a = 1;  b = 2;`` on one line."""
    lines, buf = [], ""
    for raw in text.splitlines():
        line = _strip_comment(raw).rstrip()
        if line.endswith("..."):
            buf += line[:-3] + " "
            continue
        buf += line
        lines.append(buf)
        buf = ""
    if buf:
        lines.append(buf)
    out = []
    for line in lines:
        parts, depth, cur, quote = [], 0, "", False
        for ch in line:
            if ch == "'":
                quote = not quote
            elif not quote and ch in "[{(":
                depth += 1
            elif not quote and ch in "]})":
                depth -= 1
            if ch == ";" and depth == 0 and not quote:
                parts.append(cur)
                cur = ""
            else:
                cur += ch
        parts.append(cur)
        out += [p.strip() for p in parts if p.strip()]
    return out


def _value(expr: str, known: dict):
    expr = expr.strip()
    if expr.startswith("'") and expr.endswith("'"):
        return expr[1:-1]
    if expr.startswith("{") and expr.endswith("}"):
        return re.findall(r"'([^']*)'", expr)
    if expr.startswith("[") and expr.endswith("]"):
        items = [t for t in re.split(r"[\s,;]+", expr[1:-1]) if t]
        return [_number(t) for t in items]
    if expr in ("true", "false"):
        return expr == "true"
    if re.fullmatch(r"[A-Za-z_]\w*", expr):
        return known.get(expr)                 # x_dot_min = x_min
    try:
        return _number(expr)
    except ValueError:
        return None                            # an expression (w_roi = x_max - x_min + 1): not needed


def _number(t: str):
    v = float(t)
    return int(v) if v.is_integer() else v


def parse_matlab_params(text: str) -> dict:
    """Name -> value of every simple assignment of a MATLAB parameter block."""
    known: dict = {}
    for st in _statements(text):
        m = _ASSIGN.match(st)
        if not m:
            continue
        v = _value(m.group(2), known)
        if v is not None:
            known[m.group(1)] = v
    return known


def depth_from_code(code: str) -> float | None:
    """Folder code of the IRPHE series -> water depth in mm: "1150" -> 115, "4000" -> 400, "0900" -> 90."""
    m = re.fullmatch(r"(\d{4})", str(code).strip())
    return int(m.group(1)) / 10 if m else None


def params_to_values(params: dict, depth_hint: float | None = None) -> tuple[dict, list[str]]:
    """{section: {key: value}} for :class:`slosh.gui.config_doc.ConfigDoc`, and notes."""
    values: dict = {}
    notes: list[str] = []
    for mname, (sec, key) in MAPPING.items():
        if mname in params:
            values.setdefault(sec, {})[key] = params[mname]
    for mname, what in INFO_ONLY.items():
        if mname in params:
            notes.append(f"{mname} = {params[mname]!r}: {what}")
    tank = values.setdefault("tank", {})
    if "water_depth_mm" not in tank and depth_hint:
        tank["water_depth_mm"] = depth_hint
        notes.append(f"water depth not in the file: {depth_hint:g} mm, from the folder name")
    if "filter_mode" not in values.get("detection", {}):
        notes.append("MODO_FILTRO not in the file: V_drop (the default) — check it in the ROI view")
    for mname, what in (("y_max_busca_roi", "y_max_search: 808 px (the value of the 400 mm series)"),
                        ("margem_parede_px", "wall_margin_px: 2 px"), ("w_tanque_mm", "tank width: 500 mm"),
                        ("janela_busca", "search_window: 200 px")):
        if mname not in params:
            notes.append(f"{mname} not in the file: {what} from the template — check it")
    runs = values.get("runs", {})
    if runs:
        n = len(runs.get("freq", []))
        for k in ("t_start", "t_end"):
            if len(runs.get(k, [])) != n:
                notes.append(f"runs: {n} frequencies but {len(runs.get(k, []))} values of {k} — fix the [runs] lists")
    for sec, key in REQUIRED:
        if key not in values.get(sec, {}):
            notes.append(f"MISSING: [{sec}] {key}")
    if "x_min" in values.get("roi", {}) and "x_min" not in values.get("roi_dots", {}):
        values["roi_dots"]["x_min"] = values["roi"]["x_min"]          # V12: the dot band spans the ROI
        values["roi_dots"]["x_max"] = values["roi"].get("x_max")
    return values, notes


def _settings_of_calibration(raw: Path, values: dict) -> list[str]:
    """The dot ROI and the dot enhancement the MATLAB calibration was made with
    (it records them): they win over the parameter file, which may have been
    edited afterwards — otherwise slosh refuses the calibration."""
    from .calibration import load_matlab_calibration
    try:
        cal = load_matlab_calibration(raw / "calibracao_decaimento.mat", raw / "offsets_paredes.mat")
    except Exception as e:  # noqa: BLE001
        return [f"the MATLAB calibration could not be read ({e})"]
    notes = []
    if cal.roi_dots_matlab is not None:
        rd = dict(zip(("y_min", "y_max", "x_min", "x_max"), cal.roi_dots_matlab))
        old = values.get("roi_dots", {})
        if any(old.get(k) != v for k, v in rd.items()):
            notes.append(f"dot ROI of the parameter file {tuple(old.get(k) for k in rd)} differs from the one the "
                         f"calibration was made with {cal.roi_dots_matlab}: the calibration's is used")
            values["roi_dots"] = rd
    if cal.dot_enhance != bool(values.get("detection", {}).get("dot_enhance", False)):
        notes.append(f"dot enhancement: the calibration was made with dot_enhance = {cal.dot_enhance}: used")
        values.setdefault("detection", {})["dot_enhance"] = bool(cal.dot_enhance)
    return notes


def import_matlab_params(txt: Path, out: Path, name: str | None = None, experiment: Path | None = None,
                         code: str | None = None, description: str = "") -> tuple[Path, list[str]]:
    """Writes a slosh configuration ``out`` from a MATLAB parameter file.

    ``code``: the depth folder code ("1150"), guessed from the file name when
    not given; ``experiment``: folder that contains the depth folders (videos
    in ``<experiment>/<code>/``, MATLAB calibration in ``<code>/dados_brutos``).
    Returns the path and the notes (what was guessed or is missing).
    """
    from .gui.config_doc import ConfigDoc, rel_path   # Qt-free (tomlkit)

    txt, out = Path(txt), Path(out)
    params = parse_matlab_params(txt.read_text(encoding="utf-8", errors="replace"))
    numbers = re.findall(r"\d+", txt.stem)            # "064 1150 DADOS" -> series 064, depth code 1150
    prefix = numbers[0] if numbers else ""
    if code is None and len(numbers) > 1:
        code = numbers[1].ljust(4, "0")                # "090" -> 0900 (90 mm), "40" (40CM) -> 4000 (400 mm)
    values, notes = params_to_values(params, depth_from_code(code) if code else None)
    name = name or out.stem
    doc = ConfigDoc.new(name)
    base = out.parent
    paths = {}
    if experiment is not None and code:
        folder = Path(experiment) / code
        stem = f"{prefix}_{code}" if prefix else code
        paths["video"] = rel_path(folder / f"{stem}_{{freq}}.mp4", base)
        raw = folder / "dados_brutos"
        if (raw / "calibracao_decaimento.mat").is_file() and (raw / "offsets_paredes.mat").is_file():
            paths["decay_calibration"] = rel_path(raw / "calibracao_decaimento.mat", base)
            paths["wall_offsets"] = rel_path(raw / "offsets_paredes.mat", base)
            notes.append(f"MATLAB calibration of {raw}: used until `slosh calibrate` / the Calibration page")
            notes += _settings_of_calibration(raw, values)
        if not any(folder.glob(f"{stem}_*.mp4")):
            notes.append(f"no video found as {folder / (stem + '_<freq>.mp4')} — set it with *Pick a video…*")
    from .paths import results_dir
    repo_results = results_dir()
    paths["output_data"] = rel_path(repo_results / name / "data", base)
    paths["output_figures"] = rel_path(repo_results / name / "figures", base)
    values.setdefault("paths", {}).update(paths)
    depth = values.get("tank", {}).get("water_depth_mm")
    auto = ", ".join(x for x in (f"series {prefix}" if prefix else "",
                                 f"water depth {depth:g} mm" if depth else "") if x)
    values[""] = {"name": name, "description": description or f"{auto} (imported from {txt.name})".lstrip(" ")}
    if prefix:
        values.setdefault("output", {})["figure_prefix"] = prefix
    values.setdefault("reading", {})["decoder"] = "auto"
    doc.update(values)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    return out, notes
