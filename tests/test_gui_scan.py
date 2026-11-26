"""Classification of the files of an experiment folder (no Qt)."""

from pathlib import Path

from slosh.gui.scan import classify, freq_from_name, human_size, list_folder, summarize


def _make(folder: Path, names):
    for n in names:
        p = folder / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 10)


def test_freq_from_name():
    assert freq_from_name("064_4000_0960") == ("0960", 0.96, False)
    assert freq_from_name("064_4000_1000d") == ("1000d", None, True)
    assert freq_from_name("some_video") == (None, None, False)


def test_classify(tmp_path):
    _make(tmp_path, ["064_4000_0960.mp4", "064_4000_1000d.MP4", "other.mp4",
                     "calibracao_decaimento.mat", "offsets_paredes.mat", "x.mat",
                     "response_phase.dat", "dados_fase.dat",
                     "cm_x_0960.dat", "dados_movimento_cm_0960.dat",
                     "result_0960.npz", "resultado_0950.npz", "random.dat",
                     "cfg.toml", "fig.png", "notes.txt", "doc.pdf"])
    t = {p.name: classify(p) for p in tmp_path.iterdir()}
    assert (t["064_4000_0960.mp4"].kind, t["064_4000_0960.mp4"].omega) == ("video_freq", 0.96)
    assert t["064_4000_1000d.MP4"].kind == "video_decay"
    assert t["other.mp4"].kind == "video"
    assert t["calibracao_decaimento.mat"].category == "Calibration"
    assert t["offsets_paredes.mat"].kind == "calibration"
    assert t["x.mat"].kind == "mat"
    # current and legacy result names are both recognised
    assert t["response_phase.dat"].kind == t["dados_fase.dat"].kind == "dat_response"
    assert (t["cm_x_0960.dat"].kind, t["cm_x_0960.dat"].freq) == ("dat_series", "0960")
    assert (t["dados_movimento_cm_0960.dat"].kind, t["dados_movimento_cm_0960.dat"].freq) == ("dat_series", "0960")
    assert t["result_0960.npz"].omega == 0.96
    assert t["resultado_0950.npz"].omega == 0.95
    assert t["random.dat"].kind == "dat"
    assert t["cfg.toml"].category == "Configs"
    assert t["fig.png"].category == "Figures"
    assert t["doc.pdf"].label == "PDF file"


def test_list_folder_folders_first_and_hides_dotfiles(tmp_path):
    _make(tmp_path, ["b.txt", "a.txt", ".hidden", "zz/file.txt"])
    names = [e.name for e in list_folder(tmp_path)]
    assert names == ["zz", "a.txt", "b.txt"]


def test_summary_of_an_experiment(tmp_path):
    _make(tmp_path, ["064_4000_0950.mp4", "064_4000_0900.mp4", "064_4000_1000d.mp4",
                     "dados_brutos/calibracao_decaimento.mat", "dados_brutos/offsets_paredes.mat",
                     "dados_brutos/dados_fase.dat", "results/cm_x_0900.dat",
                     "figures/fig.png"])
    s = summarize(tmp_path)
    assert s.omegas == [0.9, 0.95]
    assert [v.name for v in s.videos_decay] == ["064_4000_1000d.mp4"]
    assert s.calibration_complete
    assert sorted(p.name for p in s.result_folders) == ["dados_brutos", "results"]


def test_summary_incomplete_calibration(tmp_path):
    _make(tmp_path, ["064_4000_0950.mp4", "offsets_paredes.mat"])
    s = summarize(tmp_path)
    assert not s.calibration_complete and "offsets_paredes.mat" in s.calibration


def test_human_size():
    assert human_size(None) == ""
    assert human_size(512) == "512 B"
    assert human_size(1536) == "1.5 KB"
    assert human_size(3 * 1024**3) == "3.0 GB"


def test_video_pattern(tmp_path):
    from slosh.gui.scan import list_folder, summarize, video_pattern
    _make(tmp_path, ["064_4000_0900.mp4", "064_4000_0950.mp4", "064_4000_1000d.mp4", "other_0900.avi"])
    s = summarize(tmp_path, list_folder(tmp_path))
    assert video_pattern(s.videos_freq) == tmp_path / "064_4000_{freq}.mp4"   # the most common one
    assert video_pattern([]) is None
