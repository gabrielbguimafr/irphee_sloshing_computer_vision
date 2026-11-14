# Contribuindo com o slosh-python

## Fluxo

1. Crie um branch a partir de `main`.
2. Rode `pytest` antes e depois da sua mudança.
3. Se a mudança afeta resultados numéricos, rode a bateria de referência e
   anexe ao pull request a saída de
   `python tools/compare_matlab.py <dados_antes> <dados_depois> <freqs>`.
4. Descreva no PR o que mudou fisicamente (o que mede, em que unidade, com que convenção de sinal).

## Regras de código

- Índices **0-based** em todo o pacote. Converta valores do MATLAB só em `config.py`/`calibration.py`.
- Posições em px ficam em variáveis com sufixo `_px` ou dentro de ROI explícita; mm com `_mm`.
- Nada de `np.round` em índices: use `matlab_compat.round_half_away`.
- Algoritmos novos de detecção entram como **novo modo** (ex.: `modo_filtro = "novo"`),
  sem substituir o existente, até serem validados.
- Funções puras (sem I/O) em `surface.py`, `dots.py` e `physics.py`. Leitura e escrita ficam em `pipeline.py`/`video.py`.
- Comentários e docstrings em português.

## Testes

- `tests/` usa imagens sintéticas e roda em segundos. Toda função nova de
  `surface`/`dots`/`physics` deve ganhar um teste.
- Testes com vídeo real ficam fora do CI. Use `--max-frames` para iterar rápido.
