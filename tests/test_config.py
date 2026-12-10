"""Configuration files: current English keys and legacy Portuguese keys."""

from pathlib import Path

import pytest

from slosh.config import load_config, normalize_legacy

COMMON = """
[roi]
y_min = 990
y_max = 2000
x_min = 380
x_max = 1580

[roi_dots]
y_min = 1848
y_max = 1951
x_min = 380
x_max = 1580

[roi_x_freq]
"0950" = [400, 1560]
"""

CURRENT = """
name = "test"
[paths]
video = "videos/064_4000_{freq}.mp4"
output_data = "out"
decay_calibration = "cal/calibracao_decaimento.mat"
wall_offsets = "cal/offsets_paredes.mat"
[tank]
width_mm = 500
water_depth_mm = 400
[detection]
filter_mode = "M_rise"
search_window = 150
y_max_search = 700
wall_margin_px = 3
dot_enhance = true
dot_enhance_method = "channel"
[detection.y_max_search_freq]
"0950" = 555
[reading]
mode = "sequential"
[output]
save_eta = false
error_type = "sem"
save_figures = false
figure_prefix = "064"
[display]
show_frames = true
step = 3
[runs]
freq = ["0900", "0950"]
t_start = [40, 50]
t_end = [90, 80]
""" + COMMON

LEGACY = """
nome = "test"
[caminhos]
video = "videos/064_4000_{freq}.mp4"
saida_dados = "out"
calibracao_decaimento = "cal/calibracao_decaimento.mat"
offsets_paredes = "cal/offsets_paredes.mat"
[tanque]
largura_mm = 500
altura_agua_mm = 400
[deteccao]
modo_filtro = "M_rise"
janela_busca = 150
y_max_busca = 700
margem_parede_px = 3
usar_realce_dot = true
metodo_realce_dot = "canal"
[deteccao.y_max_busca_freq]
"0950" = 555
[leitura]
modo = "sequencial"
[saida]
salvar_eta = false
tipo_erro = "sem"
salvar_graficos = false
prefixo_figuras = "064"
[visualizacao]
mostrar_frames = true
passo = 3
[ensaios]
freq = ["0900", "0950"]
t_inicio = [40, 50]
t_final = [90, 80]
""" + COMMON


def _write(tmp_path: Path, name: str, text: str) -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_current_keys(tmp_path):
    cfg = load_config(_write(tmp_path, "cur.toml", CURRENT))
    assert cfg.legacy_keys == []
    assert cfg.filter_mode == "M_rise" and cfg.search_window == 150
    assert cfg.y_max_for("0950") == 555 and cfg.y_max_for("0900") == 700
    assert cfg.roi_for("0950").x0 == 399
    assert cfg.read_mode == "sequential" and cfg.error_type == "sem"
    assert cfg.dot_enhance and cfg.dot_enhance_method == "channel"
    assert cfg.show_frames and cfg.display_step == 3
    assert cfg.figure_prefix == "064" and not cfg.save_figures and not cfg.save_eta
    assert [r.t_start for r in cfg.runs] == [40.0, 50.0]
    assert cfg.output_figures == cfg.output_data == tmp_path / "out"


def test_legacy_keys_give_the_same_config(tmp_path):
    cur = load_config(_write(tmp_path, "cur.toml", CURRENT))
    old = load_config(_write(tmp_path, "old.toml", LEGACY))
    assert old.legacy_keys                         # the old names are reported
    old.legacy_keys = []
    assert old == cur                              # ...and everything else is identical


def test_legacy_report_lists_renames():
    _, used = normalize_legacy({"ensaios": {"t_inicio": [1], "freq": ["0900"], "t_final": [2]},
                                "leitura": {"modo": "sequencial"}})
    assert "[ensaios] -> [runs]" in used
    assert "[runs] t_inicio -> t_start" in used
    assert '[reading] mode = "sequencial" -> "sequential"' in used


def test_new_name_wins_over_old(tmp_path):
    d, _ = normalize_legacy({"output": {"error_type": "std", "tipo_erro": "sem"}})
    assert d["output"] == {"error_type": "std"}


def test_example_config_in_the_repository_loads():
    example = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "config_example.toml"
    cfg = load_config(example)
    assert cfg.legacy_keys == [] and len(cfg.runs) == 18


def test_mismatched_run_lists(tmp_path):
    bad = CURRENT.replace("t_end = [90, 80]", "t_end = [90]")
    with pytest.raises(ValueError):
        load_config(_write(tmp_path, "bad.toml", bad))


def test_output_folder_override(tmp_path):
    """--output / interface "Change…": data/ and figures/ inside the folder;
    the calibration stays where it was unless the new folder has one."""
    from slosh.config import load_config

    (tmp_path / "c.toml").write_text(
        '[paths]\nvideo = "v_{freq}.mp4"\noutput_data = "res/data"\noutput_figures = "res/fig"\n'
        "[roi]\ny_min = 1\ny_max = 10\nx_min = 1\nx_max = 10\n"
        "[roi_dots]\ny_min = 1\ny_max = 10\nx_min = 1\nx_max = 10\n"
        '[runs]\nfreq = ["0900"]\nt_start = [1]\nt_end = [2]\n', encoding="utf-8")
    c = load_config(tmp_path / "c.toml")
    assert c.output_data == tmp_path / "res" / "data" and c.output_data.is_absolute()
    old_cal = c.calibration
    old_cal.parent.mkdir(parents=True)
    old_cal.write_text("{}")
    c.set_output_folder(tmp_path / "elsewhere")
    assert c.output_data == tmp_path / "elsewhere" / "data"
    assert c.output_figures == tmp_path / "elsewhere" / "figures"
    assert c.calibration == old_cal                              # still found
    (tmp_path / "elsewhere" / "data").mkdir(parents=True)
    (tmp_path / "elsewhere" / "data" / "calibration.json").write_text("{}")
    c.set_output_folder(tmp_path / "elsewhere")
    assert c.calibration == tmp_path / "elsewhere" / "data" / "calibration.json"


def test_crest_trough_exclusion(tmp_path):
    """[detection] crest_trough_exclude_pct: percentiles 100−p / p of ζ (V12: 1); 0 = max/min."""
    import numpy as np

    from slosh.config import load_config
    from slosh.physics import frame_metrics

    w = 200
    profile = np.full(w, 100.0)                 # still water at y_ref = 100 ...
    profile[60:110] = 80.0                      # ... a crest 20 px high, 50 columns wide
    profile[150] = 40.0                         # one wrong column (run-up spike, 60 px)
    profile[170] = 130.0                        # one wrong column below
    args = (profile, 100.0, 100, 0, w - 1, 400.0, 0.5)
    assert frame_metrics(*args).crest_px == pytest.approx(20.0)           # default 1 %: spike ignored
    assert frame_metrics(*args, crest_exclude_pct=1.0).trough_px == pytest.approx(0.0)
    m0 = frame_metrics(*args, crest_exclude_pct=0.0)                       # plain max / min
    assert (m0.crest_px, m0.trough_px) == (60.0, -30.0)

    base = ('[paths]\nvideo = "v_{freq}.mp4"\noutput_data = "d"\n'
            "[roi]\ny_min = 1\ny_max = 10\nx_min = 1\nx_max = 10\n"
            "[roi_dots]\ny_min = 1\ny_max = 10\nx_min = 1\nx_max = 10\n"
            '[runs]\nfreq = ["0900"]\nt_start = [1]\nt_end = [2]\n')
    (tmp_path / "a.toml").write_text(base, encoding="utf-8")
    assert load_config(tmp_path / "a.toml").crest_exclude_pct == 1.0       # V12 default
    (tmp_path / "b.toml").write_text(base + "[detection]\ncrest_trough_exclude_pct = 2.5\n", encoding="utf-8")
    assert load_config(tmp_path / "b.toml").crest_exclude_pct == 2.5
    (tmp_path / "c.toml").write_text(base + "[detection]\ncrest_trough_exclude_pct = 60\n", encoding="utf-8")
    with pytest.raises(ValueError, match="crest_trough_exclude_pct"):
        load_config(tmp_path / "c.toml")


def test_every_problem_is_reported_at_once(tmp_path):
    """Before: only the first problem was reported, so a file was fixed one error
    per attempt. Now all of them come in one ConfigError (still a ValueError)."""
    from slosh.config import ConfigError
    text = (CURRENT.replace('video = "videos/064_4000_{freq}.mp4"\n', "")          # missing key
                   .replace('error_type = "sem"', 'error_type = "max"')           # bad choice
                   .replace('figure_prefix = "064"', 'figure_prefix = "../x"')    # unsafe file name
                   .replace("t_start = [40, 50]", 't_start = [95, "a"]')           # two bad runs
            + '\n[calibration]\nscale_from = "ruler"\n')
    (tmp_path / "c.toml").write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError) as e:
        load_config(tmp_path / "c.toml")
    errs = e.value.errors
    assert isinstance(e.value, ValueError) and len(errs) == 6, errs
    for part in ("missing: [paths] video", "error_type", "figure_prefix", "t_end of 0900", "t_start of 0950",
                 "scale_from"):
        assert any(part in x for x in errs), (part, errs)
    assert str(e.value).startswith("6 problems:") and all(x in str(e.value) for x in errs)


def test_one_problem_keeps_its_own_message(tmp_path):
    from slosh.config import ConfigError
    (tmp_path / "c.toml").write_text(CURRENT.replace('error_type = "sem"', 'error_type = "max"'), encoding="utf-8")
    with pytest.raises(ConfigError, match=r"^\[output\] error_type must be one of"):
        load_config(tmp_path / "c.toml")
