"""`slosh results`: the response curve and the state of the videos as text (slosh.results_report)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from slosh.cli import main
from slosh.config import load_config
from slosh.results_report import export, only_freqs, report_text, response_table

EXAMPLE = Path(__file__).parent / "fixtures" / "config_example.toml"


@pytest.fixture
def series(tmp_path):
    """A configuration whose results folder has two response files and a history."""
    data = tmp_path / "out" / "data"
    data.mkdir(parents=True)
    np.savetxt(data / "response_cm_x.dat", [[0.90, 0.87, 0.01], [0.95, 5.24, 0.03], [1.00, 3.37, 0.05]])
    np.savetxt(data / "response_phase.dat", [[0.90, -4.0, 0.1], [1.00, -163.0, 1.1]])     # no 0.95 here
    lines = [
        {"freq": "0900", "state": "done", "when": "2026-12-03T20:59:11"},
        {"freq": "0950", "state": "failed", "when": "2026-12-03T21:00:00", "error": "ValueError: no surface"},
        {"freq": "0950", "state": "done", "when": "2026-12-03T21:13:40",
         "warnings": ["a dot rebuilt from the other in 31.0 % of the frames (limit 30 %)"]},
        {"freq": "1000", "state": "failed", "when": "2026-12-03T21:18:29", "error": "OSError: cannot read"},
    ]
    (data / "processing_history.jsonl").write_text("\n".join(json.dumps(e) for e in lines) + "\n", encoding="utf-8")
    (data / "duffing_fit.dat").write_text("1 2 3\n")
    (tmp_path / "out" / "figures").mkdir()
    (tmp_path / "out" / "figures" / "cm_x_0900.png").write_bytes(b"png")
    text = EXAMPLE.read_text(encoding="utf-8")
    text = text.replace('output_data = "../results/example/data"', 'output_data = "out/data"')
    text = text.replace('output_figures = "../results/example/figures"', 'output_figures = "out/figures"')
    (tmp_path / "c.toml").write_text(text, encoding="utf-8")
    return tmp_path / "c.toml"


def test_response_table_aligns_the_files(series):
    cfg = load_config(series)
    omegas, cols = response_table(cfg.output_data)
    assert omegas.tolist() == [0.9, 0.95, 1.0]
    assert [c.name for c in cols] == ["X_hat %", "phase deg"]
    assert cols[0].values.tolist() == [0.87, 5.24, 3.37] and cols[0].errors.tolist() == [0.01, 0.03, 0.05]
    assert np.isnan(cols[1].values[1])                                   # 0.95 is not in response_phase.dat
    om, cs = only_freqs(omegas, cols, ["0950"])
    assert om.tolist() == [0.95] and cs[0].values.tolist() == [5.24]


def test_report_text(series):
    text = report_text(load_config(series))
    assert "0.9500  5.240 ± 0.030" in text
    assert "largest X_hat: 5.240 % at Omega = 0.9500" in text
    assert "0900  done 2026-12-03 20:59:11" in text
    assert "0950  done 2026-12-03 21:13:40  — a dot rebuilt" in text           # the last line of the history wins
    assert "1000  FAILED 2026-12-03 21:18:29: OSError: cannot read" in text
    assert "0905  not processed yet" in text                                # in the runs, never processed
    assert "2 processed (1 with warnings), 1 failed" in text
    assert "duffing_fit.dat" in text and "1 figure(s)" in text
    short = report_text(load_config(series), freqs=["0900"], videos=False)
    assert "Videos:" not in short and "0.9500" not in short and "0.9000" in short


def test_report_without_results(tmp_path):
    (tmp_path / "c.toml").write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    cfg = load_config(tmp_path / "c.toml")
    cfg.set_output_folder(tmp_path / "nothing")
    assert "No results folder yet" in report_text(cfg)


@pytest.mark.parametrize("suffix", [".csv", ".xlsx", ".dat"])
def test_export(series, tmp_path, suffix):
    omegas, cols = response_table(load_config(series).output_data)
    p = export(tmp_path / f"table{suffix}", omegas, cols)
    assert p.stat().st_size > 0
    if suffix == ".csv":
        rows = p.read_text(encoding="utf-8").splitlines()
        assert rows[0] == "Omega,X_hat_pct,err_X_hat_pct,phase_deg,err_phase_deg" and len(rows) == 4


def test_cli_results(series, tmp_path, capsys):
    assert main(["results", str(series), "--export", str(tmp_path / "t.csv")]) == 0
    out = capsys.readouterr().out
    assert "Response curve (3 frequencies" in out and "Table written" in out
    assert (tmp_path / "t.csv").is_file()
    assert main(["results", str(series), "--freq", "0900", "--no-videos"]) == 0
    assert "Videos:" not in capsys.readouterr().out
    assert main(["results", str(series), "--output", str(tmp_path / "empty"), "--export", str(tmp_path / "x.csv")]) == 1
