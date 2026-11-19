"""Classificação dos arquivos de uma pasta de ensaio (sem Qt)."""

from pathlib import Path

from slosh.gui.scan import classificar, freq_do_nome, listar, resumir, tamanho_legivel


def _criar(pasta: Path, nomes):
    for n in nomes:
        p = pasta / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 10)


def test_freq_do_nome():
    assert freq_do_nome("064_4000_0960") == ("0960", 0.96, False)
    assert freq_do_nome("064_4000_1000d") == ("1000d", None, True)
    assert freq_do_nome("video_qualquer") == (None, None, False)


def test_classificar(tmp_path):
    _criar(tmp_path, ["064_4000_0960.mp4", "064_4000_1000d.MP4", "outro.mp4",
                      "calibracao_decaimento.mat", "offsets_paredes.mat", "x.mat",
                      "dados_fase.dat", "dados_movimento_cm_0960.dat", "resultado_0960.npz",
                      "cfg.toml", "fig.png", "notas.txt", "doc.pdf"])
    t = {p.name: classificar(p) for p in tmp_path.iterdir()}
    assert (t["064_4000_0960.mp4"].tipo, t["064_4000_0960.mp4"].omega) == ("video_freq", 0.96)
    assert t["064_4000_1000d.MP4"].tipo == "video_decaimento"
    assert t["outro.mp4"].tipo == "video"
    assert t["calibracao_decaimento.mat"].categoria == "Calibração"
    assert t["offsets_paredes.mat"].tipo == "calibracao"
    assert t["x.mat"].tipo == "mat"
    assert t["dados_fase.dat"].tipo == "dat_agregado"
    assert (t["dados_movimento_cm_0960.dat"].tipo, t["dados_movimento_cm_0960.dat"].freq) == ("dat_serie", "0960")
    assert t["resultado_0960.npz"].omega == 0.96
    assert t["cfg.toml"].categoria == "Configurações"
    assert t["fig.png"].categoria == "Figuras"
    assert t["doc.pdf"].rotulo == "Arquivo PDF"


def test_listar_pastas_primeiro_e_oculta_pontos(tmp_path):
    _criar(tmp_path, ["b.txt", "a.txt", ".oculto", "zz/arq.txt"])
    nomes = [e.nome for e in listar(tmp_path)]
    assert nomes == ["zz", "a.txt", "b.txt"]


def test_resumo_de_um_ensaio(tmp_path):
    _criar(tmp_path, ["064_4000_0950.mp4", "064_4000_0900.mp4", "064_4000_1000d.mp4",
                      "dados_brutos/calibracao_decaimento.mat", "dados_brutos/offsets_paredes.mat",
                      "dados_brutos/dados_fase.dat", "dados_python/dados_movimento_cm_0900.dat",
                      "imagens/fig.png"])
    r = resumir(tmp_path)
    assert r.omegas == [0.9, 0.95]
    assert [v.nome for v in r.videos_decaimento] == ["064_4000_1000d.mp4"]
    assert r.calibracao_completa
    assert sorted(p.name for p in r.pastas_resultado) == ["dados_brutos", "dados_python"]


def test_resumo_calibracao_incompleta(tmp_path):
    _criar(tmp_path, ["064_4000_0950.mp4", "offsets_paredes.mat"])
    r = resumir(tmp_path)
    assert not r.calibracao_completa and "offsets_paredes.mat" in r.calibracao


def test_tamanho_legivel():
    assert tamanho_legivel(None) == ""
    assert tamanho_legivel(512) == "512 B"
    assert tamanho_legivel(1536) == "1.5 KB"
    assert tamanho_legivel(3 * 1024**3) == "3.0 GB"
