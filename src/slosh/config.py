"""Configuração de um ensaio (equivalente aos BLOCOS 0–2 do V12).

Tudo que no MATLAB era editado no topo do script fica num arquivo TOML por
série de ensaios (ver ``configs/exemplo_064_4000.toml``). ROIs no TOML usam
a MESMA convenção do MATLAB (pixels 1-based, inclusivos) para que os números
possam ser copiados do V12 sem conversão; a conversão para 0-based acontece
aqui, em ``Roi``.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib


@dataclass(frozen=True)
class Roi:
    """Retângulo em coordenadas 0-based, fim EXCLUSIVO (fatiamento NumPy)."""

    y0: int
    y1: int
    x0: int
    x1: int

    @classmethod
    def from_matlab(cls, y_min, y_max, x_min, x_max) -> "Roi":
        return cls(y_min - 1, y_max, x_min - 1, x_max)

    @property
    def h(self) -> int:
        return self.y1 - self.y0

    @property
    def w(self) -> int:
        return self.x1 - self.x0

    def crop(self, img):
        return img[self.y0 : self.y1, self.x0 : self.x1]


@dataclass
class Run:
    freq: str
    t_inicio: float
    t_final: float
    video: Path


@dataclass
class Config:
    name: str
    video_pattern: str
    output_dat: Path
    output_img: Path
    calib_decaimento: Path
    offsets_paredes: Path
    roi: Roi
    roi_dots: Roi
    runs: list[Run]
    w_tanque_mm: float = 500.0
    h_agua_mm: float = 400.0
    modo_filtro: str = "V_drop"
    janela_busca: int = 200
    y_max_busca: int = 808
    y_max_busca_freq: dict[str, int] = field(default_factory=dict)
    roi_x_freq: dict[str, tuple[int, int]] = field(default_factory=dict)
    margem_parede_px: int = 2
    usar_realce_dot: bool = False
    metodo_realce_dot: str = "tophat"
    seek: str = "seek"  # 'seek' (rápido) ou 'sequencial' (paridade estrita com o MATLAB)
    salvar_eta: bool = True
    tipo_erro: str = "std"  # barras de erro: 'std' (dispersão) | 'sem' (erro padrão da média)
    salvar_graficos: bool = True  # as 10 figuras do V12 (.png em output_img)
    prefixo_figuras: str = "064"  # entra no nome das figuras por vídeo, ex.: movimento_cm_064_0960.png
    mostrar_frames: bool = False  # janela com a detecção frame a frame (MOSTRAR_FRAMES do V12)
    passo_vis: int = 1            # desenha 1 a cada N frames (todos são processados)

    def roi_for(self, freq: str) -> Roi:
        if freq in self.roi_x_freq:
            x_min, x_max = self.roi_x_freq[freq]
            return Roi(self.roi.y0, self.roi.y1, x_min - 1, x_max)
        return self.roi

    def y_max_for(self, freq: str) -> int:
        return int(self.y_max_busca_freq.get(freq, self.y_max_busca))


def load_config(path: str | Path) -> Config:
    path = Path(path)
    with open(path, "rb") as fh:
        d = tomllib.load(fh)

    base = path.parent
    def p(x):  # caminhos relativos ao arquivo de config
        q = Path(x)
        return q if q.is_absolute() else (base / q)

    paths = d["caminhos"]
    roi = d["roi"]
    dots = d["roi_dots"]
    det = d.get("deteccao", {})
    tanque = d.get("tanque", {})
    ens = d["ensaios"]

    freqs = ens["freq"]
    ti, tf = ens["t_inicio"], ens["t_final"]
    if not (len(freqs) == len(ti) == len(tf)):
        raise ValueError("ensaios.freq, t_inicio e t_final precisam ter o mesmo tamanho")
    pattern = paths["video"]
    runs = [Run(f, float(a), float(b), p(pattern.format(freq=f))) for f, a, b in zip(freqs, ti, tf)]

    return Config(
        name=d.get("nome", path.stem),
        video_pattern=pattern,
        output_dat=p(paths["saida_dados"]),
        output_img=p(paths.get("saida_imagens", paths["saida_dados"])),
        calib_decaimento=p(paths["calibracao_decaimento"]),
        offsets_paredes=p(paths["offsets_paredes"]),
        roi=Roi.from_matlab(roi["y_min"], roi["y_max"], roi["x_min"], roi["x_max"]),
        roi_dots=Roi.from_matlab(dots["y_min"], dots["y_max"], dots["x_min"], dots["x_max"]),
        runs=runs,
        w_tanque_mm=tanque.get("largura_mm", 500.0),
        h_agua_mm=tanque.get("altura_agua_mm", 400.0),
        modo_filtro=det.get("modo_filtro", "V_drop"),
        janela_busca=det.get("janela_busca", 200),
        y_max_busca=det.get("y_max_busca", 808),
        y_max_busca_freq={str(k): int(v) for k, v in det.get("y_max_busca_freq", {}).items()},
        roi_x_freq={str(k): tuple(v) for k, v in d.get("roi_x_freq", {}).items()},
        margem_parede_px=det.get("margem_parede_px", 2),
        usar_realce_dot=det.get("usar_realce_dot", False),
        metodo_realce_dot=det.get("metodo_realce_dot", "tophat"),
        seek=d.get("leitura", {}).get("modo", "seek"),
        salvar_eta=d.get("saida", {}).get("salvar_eta", True),
        tipo_erro=_tipo_erro(d.get("saida", {}).get("tipo_erro", "std")),
        salvar_graficos=bool(d.get("saida", {}).get("salvar_graficos", True)),
        prefixo_figuras=str(d.get("saida", {}).get("prefixo_figuras", "064")),
        mostrar_frames=bool(d.get("visualizacao", {}).get("mostrar_frames", False)),
        passo_vis=max(1, int(d.get("visualizacao", {}).get("passo", 1))),
    )


def _tipo_erro(v: str) -> str:
    v = str(v).lower()
    if v not in ("std", "sem"):
        raise ValueError(f"[saida].tipo_erro deve ser 'std' ou 'sem' (recebido: {v!r})")
    return v
