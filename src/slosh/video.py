"""Leitura de vídeo.

Diferença principal para o V12: o MATLAB decodifica TODOS os frames desde o
início do arquivo até ``frame_final`` (o seek do VideoReader falhava). Aqui
o modo ``seek`` pula direto para ``frame_inicial`` — em ensaios com a janela
começando em 50–90 s isso elimina 3 000–5 400 frames 4K decodificados à toa.
O modo ``sequencial`` existe para validação de paridade com o MATLAB.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import cv2
import numpy as np


class VideoSource:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self.cap = cv2.VideoCapture(self.path)
        if not self.cap.isOpened():
            raise FileNotFoundError(f"Não consegui abrir o vídeo: {self.path}")
        self.fps = float(self.cap.get(cv2.CAP_PROP_FPS))
        self.n_frames = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    def frames(self, k_ini: int, k_fim: int, mode: str = "seek") -> Iterator[tuple[int, np.ndarray]]:
        """Itera (k, frame_bgr) para k = k_ini..k_fim (1-based, como no MATLAB)."""
        if mode == "seek":
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, k_ini - 1)
        else:
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            for _ in range(k_ini - 1):
                if not self.cap.grab():
                    return
        for k in range(k_ini, k_fim + 1):
            ok, frame = self.cap.read()
            if not ok:
                return
            yield k, frame

    def close(self):
        self.cap.release()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
