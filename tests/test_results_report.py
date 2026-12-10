"""`slosh results`: the response curve and the state of the videos as text (slosh.results_report)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from slosh.cli import main
from slosh.config import load_config
from slosh.results_report import (compare_text, export, only_freqs, plot_series, report_text,
                                  response_table, unique_labels)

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


@pytest.fixture
def other(tmp_path):
    """A second results folder (no configuration): X_hat 0.1 higher, one more Omega, no phase."""
    data = tmp_path / "other" / "data"
    data.mkdir(parents=True)
    np.savetxt(data / "response_cm_x.dat", [[0.90, 0.97, 0.02], [0.95, 5.34, 0.04], [1.05, 2.00, 0.05]])
    np.savetxt(data / "response_surface.dat", [[0.90, 4.9, -4.0, 8.9, 0.1, 0.1]])
    return tmp_path / "other"


def test_compare_text(series, other):
    a, b = load_config(series).output_data, other / "data"
    text = compare_text(["A", "B"], [a, b])
    assert "Comparing 2 series (reference: A)" in text
    assert "X_hat % (value ± error bar; differences to A" in text
    assert "0.9500  5.240 ± 0.030  5.340 ± 0.040  0.100" in text            # B - A at the same Omega
    assert "1.0500                 2.000 ± 0.050" in text                   # only in B: no difference
    assert "largest X_hat of B: 5.340 at Omega = 0.9500" in text
    assert "crest % " in text and "4.900 ± 0.100" in text                   # crest only in B
    assert "phase" not in text                                               # not asked for
    assert "phase deg" in compare_text(["A", "B"], [a, b], keys=["phase"])
    with pytest.raises(ValueError, match="unknown quantity"):
        compare_text(["A", "B"], [a, b], keys=["X"])
    assert unique_labels(["a", "a", "b", "a"]) == ["a", "a (2)", "b", "a (3)"]


def test_plot_series(series, other, tmp_path, monkeypatch):
    a, b = load_config(series).output_data, other / "data"
    out = plot_series(["A", "B"], [a, b], path=tmp_path / "f.png")
    assert out.stat().st_size > 1000
    import matplotlib.pyplot as plt
    shown = []
    monkeypatch.setattr(plt, "show", lambda *a, **k: shown.append(len(plt.gcf().axes)))
    assert plot_series(["A"], [a], keys=["X_hat", "phase"]) is None and shown == [2]   # a window, 2 panels
    plt.close("all")
    with pytest.raises(ValueError, match="no response file"):
        plot_series(["E"], [tmp_path], path=tmp_path / "e.png")


def test_cli_compare(series, other, tmp_path, capsys):
    csv, png = tmp_path / "c.csv", tmp_path / "c.png"
    assert main(["results", str(series), str(other), "--export", str(csv), "--plot", str(png)]) == 0
    out = capsys.readouterr().out
    assert "Comparing 2 series (reference: example)" in out and "other: " in out
    assert "Table written" in out and "Figure written" in out and png.stat().st_size > 1000
    head = csv.read_text(encoding="utf-8").splitlines()[0]
    assert head.startswith("Omega,example_X_hat_pct,err_example_X_hat_pct,other_X_hat_pct,err_other_X_hat_pct,"
                           "d_other_X_hat_pct")
    assert main(["results", str(other), "--no-videos"]) == 0                # a results folder alone
    out = capsys.readouterr().out
    assert "Series other" in out and "crest %" in out
    assert main(["results", str(series), str(other), "--output", str(tmp_path)]) == 1
    assert main(["results", str(series), str(other), "--quantity", "nope"]) == 1
    assert "unknown quantity" in capsys.readouterr().out
