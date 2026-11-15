# slosh-python

Análise de sloshing por visão computacional: rastreamento do tanque por
*template matching* dos dots, detecção da superfície livre coluna a coluna,
centro de massa do líquido (x e y), fase em relação ao forçamento e curvas
de resposta. É o port em Python do `COD_IRPHE_V12.m` (MATLAB), feito para
ser mantido e ampliado por quem vier depois no projeto.

## Estado atual (v0.1, novembro de 2026)

O núcleo do V12 está portado e **validado contra o MATLAB** no vídeo
`064_4000_0960` (1801 frames, janela 50–80 s). Desde 14/11/2026 o Python
acompanha o V12 de novembro: cristas e vales por **um pico por ciclo** e
**barras de erro** (`std` ou `sem`) para crista, vale, X̂, Ŷ e fase.

Referência: séries do V12 (25/06/2026), com as barras de erro calculadas por
`calcular_barras_erro_alturas.m` (`dados_barras_erro_std.dat`):

| Grandeza | MATLAB | Python | Diferença |
|---|---|---|---|
| Fase Δφ | −147.04° ± 0.70° | −147.04° ± 0.71° | 0.006° |
| X̂ (CM, % de w) | 4.831 ± 0.049 | 4.834 ± 0.036 | 0.003 p.p. |
| Ŷ (CM vertical, % de h) | 0.805 ± 0.109 | 0.806 ± 0.108 | 0.001 p.p. |
| Crista (% de w, pico por ciclo) | 30.99 ± 0.35 | 31.00 ± 0.33 | 0.010 p.p. |
| Vale (% de w, pico por ciclo) | 16.04 ± 0.12 | 16.01 ± 0.12 | 0.030 p.p. |
| Série CM-x (por frame) | — | — | RMS 0.18 mm |
| Posição do tanque | — | — | RMS 0.005 mm |

As funções novas (`stats.py`, erro da fase) foram conferidas **sem vídeo**
nas 6 alturas (98 frequências, `std` e `sem`): recalculadas a partir das
séries `.dat` do MATLAB, batem com os `dados_barras_erro_*.dat` até a
precisão do arquivo (8 algarismos). Ver `tools/validar_barras_erro.py`.

**Atenção, ambiente:** com as mesmas versões do código, a série CM-x por
frame tinha RMS de 0.05 mm contra o MATLAB na rodada de outubro e tem 0.18 mm
num ambiente instalado em 14/11 (OpenCV 5.0, NumPy 2.5, SciPy 1.18). A causa
provável é a decodificação do vídeo. Os valores agregados continuam dentro de
0.03 p.p. Até isso ser fixado, anote as versões (`pip freeze`) junto de cada
rodada de validação.

**Já portado:** leitura de vídeo, tracking dos dots (aquisição em 2
estágios, âncora adaptativa, gates de passo e de salto, reconstrução por
distância rígida), detecção da superfície (V_drop, S_rise, RG_rise, M_rise,
M_zero_cross), pós-processamento do perfil, CM x/y, η(x,t) no referencial do
tanque, fase, X̂/Ŷ, cristas/vales e todos os `.dat` com os mesmos nomes e o
mesmo formato do V12. Os `.dat` continuam abrindo com `load` no MATLAB.

**Ainda vem do MATLAB:** as calibrações (`calibracao_decaimento.mat` e
`offsets_paredes.mat`) são lidas como estão. Ver o roadmap.

## Instalação

```bash
cd slosh-python
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -e ".[dev]"
pytest                          # testes sintéticos, não precisam de vídeo
```

## Uso

Cada série de ensaios tem um arquivo TOML com o que antes ficava nos BLOCOS
0–2 do V12: ROIs, frequências, janelas temporais e caminhos
(ver `configs/exemplo_064_4000.toml`).

```bash
slosh run configs/exemplo_064_4000.toml                 # bateria inteira
slosh run configs/exemplo_064_4000.toml --freq 0960     # só uma frequência
slosh run configs/exemplo_064_4000.toml --max-frames 300  # teste rápido
python tools/compare_matlab.py <dados_matlab> <dados_python> 0960   # validação
python tools/validar_barras_erro.py ../0_64_por_cento std            # barras de erro, sem vídeo
```

Além dos `.dat`, cada vídeo gera um `resultado_<freq>.npz` com todas as
séries (`numpy.load`).

## Organização do código

```
src/slosh/
  config.py         BLOCOS 0–2: arquivo TOML -> Config (ROIs na convenção do MATLAB)
  calibration.py    leitura dos .mat de calibração do MATLAB (+ validações do BLOCO 3.7)
  video.py          leitura com seek direto para t_inicio
  dots.py           realce_dot + detectar_dots_template + máquina de estados do tracking
  surface.py        detectar_superficie (vetorizado) + PARTE 3 (filtragem do perfil)
  physics.py        f1, CM x/y, amplitudes, fase (fit duplo + erro por segmentos), X̂ por picos
  stats.py          erro_media (std/sem) e picos_por_ciclo
  pipeline.py       loop por frame, BLOCOS 4.5–4.9 e 6, gravação dos .dat
  matlab_compat.py  equivalentes exatos de movmean, movmedian, filloutliers, findpeaks, prctile, round…
  analysis/         análises sobre os .dat (sem vídeo): error_bars (calcular_barras_erro_alturas)
tools/compare_matlab.py       comparação numérica com as saídas do V12
tools/validar_barras_erro.py  barras de erro do Python × dados_barras_erro_*.dat do MATLAB
docs/paridade_matlab.md       o que já foi portado do MATLAB e o que falta
tests/                    testes com imagens sintéticas
```

**Convenção:** todo o pacote usa índices 0-based. As conversões do MATLAB
(1-based) acontecem apenas em `config.py` (ROIs) e em `calibration.py`
(.mat).

## Desempenho

Medido numa VM de 2 núcleos (bem mais fraca que um desktop), 0960 com 1801 frames 4K HEVC:
**98 s no total**, cerca de 54 ms por frame: leitura 20 ms, superfície 31 ms,
dots 0.5 ms, resto 4 ms.

O que já ajuda:
- **Seek direto** para `t_inicio`. O V12 decodificava todos os frames desde
  o início do arquivo; no 0960 eram 3 000 frames 4K descartados (52 s só
  nisso nesta VM, contra 1.3 s com seek). O seek foi conferido frame a frame
  (frames idênticos). `[leitura] modo = "sequencial"` reproduz o comportamento antigo.
- **Superfície vetorizada:** todas as colunas de uma vez, com somas inteiras exatas.
- **`cv2.matchTemplate`** no lugar de `normxcorr2`: os dots custam 0.5 ms por frame.

## Roadmap

1. **Paridade** ✅ núcleo do V12 validado (0960), incluindo pico por ciclo e barras de erro
   do V12 de novembro. Situação completa em `docs/paridade_matlab.md`.
   Próximo passo: rodar a bateria 4000 inteira e as outras alturas
   (0900, 1150, 1250, 1350, 1465) e comparar todas com o MATLAB.
2. **Independência do MATLAB:** portar `calibrar_paredes` (cliques numa
   janela do matplotlib), `calibrar_por_decaimento`, `extrair_template_dot` e
   o método morfológico `detectar_dots` (fallback). Gravar a calibração em
   JSON/NPZ legível.
3. **Gráficos:** portar os `plot_*.m` para `slosh.plots` (matplotlib),
   incluindo a visualização frame a frame (`MOSTRAR_FRAMES`).
4. **Velocidade:**
   - processar vídeos em paralelo (`multiprocessing`; cada frequência é independente);
   - decodificar só as ROIs com aceleração por hardware (FFmpeg/PyAV com `crop`; NVDEC/QSV);
   - `numba` no laço da superfície se ainda for o gargalo.
5. **Qualidade do tracking da superfície:**
   - sub-pixel nos modos de gradiente (parábola no pico de dC, como já é feito nos dots);
   - suavização temporal coerente (filtro de Kalman / Savitzky-Golay por coluna) no lugar do
     descarte global por salto;
   - tratamento do menisco e do *run-up* nas paredes;
   - segmentação aprendida (a pasta `SAM2` sugere que isso já foi explorado) como modo opcional.
   Cada melhoria entra como **novo modo**, comparado com o atual nos mesmos vídeos.
6. **Análise:** portar o ajuste de Duffing (`ajustar_duffing`, `DUFFING_FIT_V4`) e o
   amortecimento por decaimento.
7. **Open source:** repositório no GitHub, CI rodando `pytest`, um vídeo curto de
   exemplo para teste de regressão, documentação do método.

## Como contribuir

Ver `CONTRIBUTING.md`. A regra principal: **nenhuma mudança de algoritmo
sem comparar antes e depois** nos mesmos vídeos (`tools/compare_matlab.py`
serve para qualquer par de pastas de `.dat`).

## Referência

Bäuerlein, B. & Avila, K. (2021). *Phase lag predicts nonlinear response maxima
in liquid-sloshing experiments.* J. Fluid Mech. 925, A22.
