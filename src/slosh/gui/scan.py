"""Leitura e classificação do conteúdo de uma pasta de ensaio (sem Qt).

Reconhece o que o pipeline usa e produz:

- vídeos de frequência ``<prefixo>_<freq>.mp4`` (freq = Ω×1000, 4 dígitos);
- vídeos de decaimento ``<prefixo>_<freq>d.mp4``;
- arquivos de calibração (``calibracao_decaimento.mat``, ``offsets_paredes.mat``);
- resultados (``dados_*.dat``, ``resultado_*.npz``), figuras e configurações ``.toml``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

EXT_VIDEO = {".mp4", ".avi", ".mov", ".mkv", ".m4v", ".mpg", ".mpeg", ".wmv"}
EXT_IMAGEM = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif"}
EXT_TEXTO = {".txt", ".md", ".csv", ".log", ".json", ".m", ".py"}
ARQ_CALIBRACAO = ("calibracao_decaimento.mat", "offsets_paredes.mat")

# Categorias usadas no filtro da interface (na ordem em que aparecem)
CATEGORIAS = ["Pastas", "Vídeos", "Calibração", "Resultados", "Figuras", "Configurações", "Outros"]

_RE_FREQ = re.compile(r"_(\d{4})(d?)$")          # ..._0960  |  ..._1000d
_RE_DAT_FREQ = re.compile(r"_(\d{4}d?)$")


@dataclass
class Entrada:
    """Um item da pasta, já classificado."""

    caminho: Path
    tipo: str            # chave interna (ex.: 'video_freq', 'calibracao', 'dat_agregado')
    rotulo: str          # descrição exibida na coluna "Tipo"
    categoria: str       # uma de CATEGORIAS
    tamanho: int | None  # bytes (None para pastas)
    modificado: float    # timestamp
    freq: str | None = None    # '0960', '1000d'
    omega: float | None = None  # 0.960 (None no decaimento)

    @property
    def nome(self) -> str:
        return self.caminho.name

    @property
    def eh_pasta(self) -> bool:
        return self.tipo == "pasta"


def freq_do_nome(stem: str) -> tuple[str | None, float | None, bool]:
    """'064_4000_0960' -> ('0960', 0.96, False);  '064_4000_1000d' -> ('1000d', None, True)."""
    m = _RE_FREQ.search(stem)
    if not m:
        return None, None, False
    decaimento = m.group(2) == "d"
    return m.group(1) + m.group(2), (None if decaimento else int(m.group(1)) / 1000), decaimento


def classificar(caminho: Path) -> Entrada:
    caminho = Path(caminho)
    try:
        st = caminho.stat()
        tam, mod = st.st_size, st.st_mtime
    except OSError:
        tam, mod = None, 0.0

    nome, ext, stem = caminho.name.lower(), caminho.suffix.lower(), caminho.stem

    def e(tipo, rotulo, cat, freq=None, omega=None):
        return Entrada(caminho, tipo, rotulo, cat, None if tipo == "pasta" else tam, mod, freq, omega)

    if caminho.is_dir():
        return e("pasta", "Pasta", "Pastas")

    if ext in EXT_VIDEO:
        freq, omega, dec = freq_do_nome(stem)
        if dec:
            return e("video_decaimento", "Vídeo de decaimento", "Vídeos", freq)
        if freq:
            return e("video_freq", "Vídeo de frequência", "Vídeos", freq, omega)
        return e("video", "Vídeo", "Vídeos")

    if ext == ".mat":
        if nome == "calibracao_decaimento.mat":
            return e("calibracao", "Calibração — repouso/decaimento", "Calibração")
        if nome == "offsets_paredes.mat":
            return e("calibracao", "Calibração — paredes", "Calibração")
        return e("mat", "Arquivo MATLAB (.mat)", "Outros")

    if ext == ".dat":
        m = _RE_DAT_FREQ.search(stem)
        if nome.startswith("dados_") and m:
            f = m.group(1)
            om = None if f.endswith("d") else int(f) / 1000
            return e("dat_serie", "Resultado — série temporal", "Resultados", f, om)
        if nome.startswith("dados_"):
            return e("dat_agregado", "Resultado — curva de resposta", "Resultados")
        return e("dat", "Dados (.dat)", "Resultados")

    if ext == ".npz":
        f = _RE_DAT_FREQ.search(stem)
        fr = f.group(1) if f else None
        om = int(fr) / 1000 if fr and not fr.endswith("d") else None
        return e("npz", "Resultado completo (.npz)", "Resultados", fr, om)

    if ext == ".toml":
        return e("config", "Configuração de ensaio", "Configurações")
    if ext in EXT_IMAGEM:
        return e("imagem", "Figura / imagem", "Figuras")
    if ext in EXT_TEXTO:
        return e("texto", "Texto", "Outros")
    return e("outro", f"Arquivo {ext[1:].upper()}" if ext else "Arquivo", "Outros")


def listar(pasta: Path, mostrar_ocultos: bool = False) -> list[Entrada]:
    """Conteúdo direto da pasta: subpastas primeiro, depois arquivos, por nome."""
    pasta = Path(pasta)
    itens = []
    for p in pasta.iterdir():
        if not mostrar_ocultos and (p.name.startswith(".") or p.name == "__pycache__"):
            continue
        itens.append(classificar(p))
    itens.sort(key=lambda x: (not x.eh_pasta, x.nome.lower()))
    return itens


# =========================================================================
# Resumo da pasta (o que dá para fazer com ela)
# =========================================================================
@dataclass
class Resumo:
    pasta: Path
    videos_freq: list[Entrada] = field(default_factory=list)
    videos_decaimento: list[Entrada] = field(default_factory=list)
    calibracao: dict[str, Path] = field(default_factory=dict)   # nome -> caminho encontrado
    configs: list[Path] = field(default_factory=list)
    pastas_resultado: list[Path] = field(default_factory=list)  # pastas com dados_*.dat
    n_figuras: int = 0

    @property
    def omegas(self) -> list[float]:
        return sorted(v.omega for v in self.videos_freq if v.omega is not None)

    @property
    def calibracao_completa(self) -> bool:
        return all(n in self.calibracao for n in ARQ_CALIBRACAO)


def _tem_resultados(p: Path) -> bool:
    try:
        return any(q.name.startswith("dados_") and q.suffix == ".dat" for q in p.iterdir())
    except OSError:
        return False


def resumir(pasta: Path, itens: list[Entrada] | None = None) -> Resumo:
    """Resumo da pasta e das subpastas diretas (ex.: dados_brutos/, imagens/)."""
    pasta = Path(pasta)
    itens = listar(pasta) if itens is None else itens
    r = Resumo(pasta)
    for it in itens:
        if it.tipo == "video_freq":
            r.videos_freq.append(it)
        elif it.tipo == "video_decaimento":
            r.videos_decaimento.append(it)
        elif it.tipo == "config":
            r.configs.append(it.caminho)
        elif it.tipo == "imagem":
            r.n_figuras += 1
    r.videos_freq.sort(key=lambda v: v.omega or 0)

    # calibração e resultados: na própria pasta e nas subpastas diretas
    candidatas = [pasta] + [it.caminho for it in itens if it.eh_pasta]
    for p in candidatas:
        for nome in ARQ_CALIBRACAO:
            if nome not in r.calibracao and (p / nome).is_file():
                r.calibracao[nome] = p / nome
        if _tem_resultados(p):
            r.pastas_resultado.append(p)
    return r


def tamanho_legivel(n: int | None) -> str:
    if n is None:
        return ""
    for unidade in ("B", "KB", "MB", "GB"):
        if n < 1024 or unidade == "GB":
            return f"{n:.0f} {unidade}" if unidade == "B" else f"{n:.1f} {unidade}"
        n /= 1024
    return ""
