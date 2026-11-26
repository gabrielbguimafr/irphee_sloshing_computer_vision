"""Workspace folders on Windows / macOS / Linux, first run, result folders,
and paths of configuration files made on another system."""

import sys
from pathlib import Path

import pytest

from slosh import paths as P


@pytest.fixture
def installed(monkeypatch, tmp_path):
    """slosh installed as a package (no source folder), the documents folder in tmp."""
    monkeypatch.delenv(P.ENV_HOME, raising=False)
    monkeypatch.setattr(P, "source_root", lambda: None)
    docs = tmp_path / "Documents"
    monkeypatch.setattr(P, "documents_dir", lambda platform=None: docs)
    return docs


def test_running_from_the_source_folder_keeps_configs_and_results_next_to_the_code(monkeypatch):
    monkeypatch.delenv(P.ENV_HOME, raising=False)
    root = Path(__file__).resolve().parents[1]
    assert P.source_root() == root
    assert P.workspace() == root
    assert P.configs_dir() == root / "configs" and P.example_configs_dir() == root / "configs"


def test_installed_package_uses_the_documents_folder(installed):
    assert P.workspace() == installed / "slosh"
    assert P.results_dir() == installed / "slosh" / "results"
    assert P.example_configs_dir() is None


def test_read_only_source_folder_falls_back_to_documents(monkeypatch, tmp_path):
    monkeypatch.delenv(P.ENV_HOME, raising=False)
    monkeypatch.setattr(P, "source_root", lambda: tmp_path / "opt" / "slosh")
    monkeypatch.setattr(P, "_root_writable", lambda root: False)
    monkeypatch.setattr(P, "documents_dir", lambda platform=None: tmp_path / "Docs")
    assert P.workspace() == tmp_path / "Docs" / "slosh"


def test_environment_variable_wins(monkeypatch, tmp_path):
    monkeypatch.setenv(P.ENV_HOME, str(tmp_path / "shared"))
    assert P.workspace() == (tmp_path / "shared").resolve()


def test_first_run_creates_the_folders_once_and_never_overwrites(installed):
    ws = P.ensure_workspace()
    assert ws.configs.is_dir() and ws.results.is_dir() and not ws.problems
    assert (ws.results / "README.md").is_file() and (ws.configs / "README.md").is_file()
    assert set(ws.created) >= {ws.configs, ws.results}
    (ws.results / "README.md").write_text("mine", encoding="utf-8")
    again = P.ensure_workspace()
    assert again.created == [] and (ws.results / "README.md").read_text(encoding="utf-8") == "mine"


def test_first_run_does_not_add_a_readme_to_a_folder_in_use(installed):
    (installed / "slosh" / "configs").mkdir(parents=True)
    (installed / "slosh" / "configs" / "a.toml").write_text("", encoding="utf-8")
    ws = P.ensure_workspace()
    assert not (ws.configs / "README.md").exists() and ws.results.is_dir()


def test_a_workspace_that_cannot_be_created_is_reported_not_raised(monkeypatch, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv(P.ENV_HOME, str(blocker / "slosh"))        # a file in the way: mkdir fails
    lines = []
    ws = P.ensure_workspace(log=lines.append)
    assert len(ws.problems) == 2 and any("WARNING" in s for s in lines)


# ---------------------------------------------------------------- documents folder per system
def test_documents_macos(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert P.documents_dir("darwin") == tmp_path / "Documents"


def test_documents_linux_xdg_user_dirs(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("XDG_DOCUMENTS_DIR", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    (tmp_path / ".config").mkdir()
    (tmp_path / ".config" / "user-dirs.dirs").write_text('XDG_DOCUMENTS_DIR="$HOME/Dokumente"\n', encoding="utf-8")
    assert P.documents_dir("linux") == tmp_path / "Dokumente"


def test_documents_linux_without_xdg(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("XDG_DOCUMENTS_DIR", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "nothing"))
    assert P.documents_dir("linux") == tmp_path                     # no ~/Documents: the home folder
    (tmp_path / "Documents").mkdir()
    assert P.documents_dir("linux") == tmp_path / "Documents"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows known folder")
def test_documents_windows_known_folder():
    d = P.documents_dir("win32")
    assert d.is_absolute() and d.is_dir()


# ---------------------------------------------------------------- result folders before processing
def test_prepare_output_creates_and_checks(tmp_path):
    made = P.prepare_output(tmp_path / "r" / "data", tmp_path / "r" / "figures", None)
    assert made == [tmp_path / "r" / "data", tmp_path / "r" / "figures"]
    assert P.prepare_output(tmp_path / "r" / "data") == []            # already there


def test_prepare_output_fails_clearly(tmp_path):
    f = tmp_path / "file"
    f.write_text("x", encoding="utf-8")
    with pytest.raises(OSError, match="cannot create the result folder"):
        P.prepare_output(f / "data")


# ---------------------------------------------------------------- paths in configuration files
def test_portable_paths():
    assert P.portable_path(r"..\videos\a_{freq}.mp4", "linux") == "../videos/a_{freq}.mp4"
    assert P.portable_path(r"..\videos\a.mp4", "win32") == r"..\videos\a.mp4"
    assert P.portable_path("../results/x/data", "darwin") == "../results/x/data"
    assert P.portable_path("~/videos/a.mp4", "linux") == str(Path("~/videos/a.mp4").expanduser())
    with pytest.raises(ValueError, match="Windows path"):
        P.portable_path(r"D:\videos\a.mp4", "darwin")
    assert P.portable_path(r"D:\videos\a.mp4", "win32") == r"D:\videos\a.mp4"


def test_config_written_on_windows_opens_on_linux(monkeypatch, tmp_path):
    from slosh.config import load_config
    example = (Path(__file__).parents[1] / "configs" / "example_064_4000.toml").read_text(encoding="utf-8")
    text = (example.replace('video = "../../0_64_por_cento/4000/064_4000_{freq}.mp4"',
                            'video = "..\\\\videos\\\\t_{freq}.mp4"')
            .replace('output_data = "../results/064_4000/data"', 'output_data = "..\\\\out\\\\data"'))
    cfg_dir = tmp_path / "configs"
    cfg_dir.mkdir()
    (cfg_dir / "c.toml").write_text(text, encoding="utf-8")
    monkeypatch.setattr(sys, "platform", "linux")
    cfg = load_config(cfg_dir / "c.toml")
    assert cfg.runs[0].video == (tmp_path / "videos" / "t_0900.mp4").resolve()
    assert cfg.output_data == (tmp_path / "out" / "data").resolve()
