# Paridade MATLAB → Python

Levantamento de 14/11/2026, comparando `códigos/COD_IRPHE_V12.m` (versão de
06/11/2026) e as 40 funções/scripts `.m` da pasta `códigos/` com o
`slosh-python` (commit `d52e229`).

**Resumo:** o núcleo do V12 está portado: tracking, superfície, CM, fase e os
`.dat`. As mudanças de novembro (cristas/vales por pico por ciclo e barras de
erro) foram portadas em 14/11/2026 e validadas (ver "Atualização de 14/11"
no fim). Fora do V12 ficam as calibrações, os gráficos e quase toda a análise
(amortecimento, Duffing, fase teórica), que ainda não foram portados.

Legenda: ✅ portado · ⚠️ portado mas desatualizado ou diferente · ❌ falta · 🗑️ não portar (legado)

---

## 1. `COD_IRPHE_V12.m`, bloco a bloco

| Bloco V12 | O que faz | Python | Status |
|---|---|---|---|
| BLOCO 0–2 | parâmetros, ROIs, caminhos, janelas temporais | `config.py` + TOML | ✅ (só existe o TOML da altura 4000) |
| BLOCO 0 `TIPO_ERRO` | `'std'` ou `'sem'` para as barras de erro | `[saida].tipo_erro` | ✅ |
| BLOCO 0 `MODO_DETECCAO='canny'` | detecção por Canny (fallback) | — | ❌ |
| BLOCO 0 `METODO_DOTS='morfologico'` | dots por blob (`detectar_dots.m`) | `NotImplementedError` | ❌ |
| BLOCO 0 `offset_*_default` | paredes default sem `.mat` | — | ❌ (exige o `.mat`) |
| BLOCO 3 | f₁ do modo 1 | `physics.natural_frequency` | ✅ |
| BLOCO 3.5 | calibração das paredes (`calibrar_paredes.m`) | só **lê** `offsets_paredes.mat` | ⚠️ |
| BLOCO 3.7 | calibração por decaimento + validações | só **lê** o `.mat`; validações ✅ | ⚠️ |
| BLOCO 4.0 | ROI x por freq., `y_max_busca` por freq. | `Config.roi_for`, `y_max_for` | ✅ |
| BLOCO 4.1 | px_to_mm por `dist_dots_mm` | — | 🗑️ código morto no V12: o 4.2 sobrescreve |
| BLOCO 4.35 + PARTE 1 | aquisição em 2 estágios, âncora adaptativa, gates, reconstrução | `dots.DotTracker` | ✅ |
| PARTE 2 | `detectar_superficie` (5 modos) | `surface.detect_surface` | ✅ (`M_zero_cross` com TODO de paridade nas bordas) |
| PARTE 3 | filloutliers → pchip → movmedian → salto global → máscara | `surface.postprocess_profile` | ✅ |
| PARTE 4 | CM x/y, amp. L/R, crista/vale P99/P1, η(x,t) | `physics.frame_metrics` + `pipeline` | ✅ |
| PARTE 5 | visualização frame a frame (`MOSTRAR_FRAMES`) | `viewer.FrameViewer` (`--mostrar-frames`) | ✅ (18/11) |
| BLOCO 4.5 | remoção de DC | `pipeline` | ✅ |
| BLOCO 4.6 | fase Δφ (fit duplo) | `physics.phase_fit` | ✅ |
| BLOCO 4.6 | erro da fase (fit em segmentos de 2 períodos) | `physics.phase_segment_deviations` | ✅ |
| BLOCO 4.7 / 4.7-Y | X̂, Ŷ | `physics.semi_amplitude` | ✅ |
| BLOCO 4.7 / 4.7-Y | erro de X̂ e Ŷ (dispersão de picos + vales) | `physics.semi_amplitude_samples` | ✅ |
| BLOCO 4.8 | crista/vale = média de 1 pico por ciclo (`picos_por_ciclo`) | `stats.picos_por_ciclo` | ✅ |
| BLOCO 4.8 | erro de crista e vale | `stats.erro_media` | ✅ |
| BLOCO 4.9 | 6 `.dat` por vídeo | `save_video_result` (+ `.npz`) | ✅ menos `dados_amplitudes_<f>.dat` (ver nota) |
| BLOCO 4.9 | gráficos por vídeo (F2, F3, F5, F5-Y, tanque, F8) | `plots.figuras_video` | ✅ (19/11) |
| BLOCO 4.9/5 | curvas de resposta incrementais (F4, F9, F10, F10-Y) | `plots.figuras_resposta` | ✅ (19/11) |
| BLOCO 6 | 8 `.dat` agregados (com colunas de erro) | `save_summary` | ✅ |

### Formato dos `.dat` agregados (V12 atual × Python)

| Arquivo | V12 (nov/2026) | Python antes de 14/11 |
|---|---|---|
| `dados_cm_total_percent.dat` | Ω, X̂ %, **erro X̂** | Ω, X̂ % |
| `dados_cm_y_total_percent.dat` | Ω, Ŷ %, **erro Ŷ** | Ω, Ŷ % |
| `dados_fase.dat` | Ω, Δφ °, **erro Δφ** | Ω, Δφ ° |
| `dados_superficie_percent.dat` | Ω, crista, vale, altura, **erro crista, erro vale** | Ω, crista, vale, altura |
| demais (`media_*`) | iguais | iguais |

As colunas de erro ficam no fim, então quem lê `D(:,1)`/`D(:,2)` continua funcionando.

**Nota sobre `dados_amplitudes_<f>.dat`:** o V12 grava nele o vetor
`media_maior_amp_mm_array` **inteiro** (todas as frequências até a atual), não
um valor da frequência. Parece resto de versões antigas, e nenhum script da
pasta lê esse arquivo. A sugestão é não portar e anotar a decisão aqui.

### Sobre os dados de referência

Nenhum `.dat` em `0_64_por_cento/*/dados_brutos` foi gerado pelo V12 de
novembro: todos são de junho e têm o formato antigo (2 colunas). As barras de
erro "novas" existem só nos `dados_barras_erro_<tipo>.dat` e nos
`resumo_barras_erro_*.csv`, gerados **offline** por
`calcular_barras_erro_alturas.m` a partir das séries de junho. Isso facilita a
validação: as funções novas do Python podem ser conferidas contra esses
arquivos **sem rodar nenhum vídeo**.

---

## 2. Funções e scripts fora do V12

### Usados pelo V12

| `.m` | Python | Status |
|---|---|---|
| `detectar_superficie.m` | `surface.py` | ✅ |
| `detectar_dots_template.m` | `dots.match_template_local`, `detect_dots_template` | ✅ |
| `realce_dot.m` | `dots.enhance_dot` | ⚠️ `strel('disk',12)` × elipse 25×25 do OpenCV (recalibrar se usar o realce) |
| `obter_roi_adaptativa.m`, `obter_y_max_busca.m` | `Config` | ✅ |
| `picos_por_ciclo.m` | `stats.picos_por_ciclo` (+ `matlab_compat.findpeaks`) | ✅ |
| `erro_media.m` | `stats.erro_media` | ✅ |
| `detectar_dots.m` (morfológico) | — | ❌ |
| `calibrar_paredes.m` (4 cliques + templates) | — | ❌ |
| `extrair_template_dot.m` | — | ❌ |
| `calibrar_por_decaimento.m` (22 kB) | — | ❌ |
| `plot_amp_lr`, `plot_cristas_vales`, `plot_cm`, `plot_cm_y`, `plot_tanque`, `plot_histerese` | `plots.plot_*` (mesmos nomes) | ✅ |
| `plot_curva_resposta`, `plot_diagrama_fase`, `plot_curva_cm`, `plot_curva_cm_y` (com barras de erro) | `plots.plot_*` (mesmos nomes) | ✅ |

### Análise e pós-processamento (rodam sobre os `.dat`)

| `.m` | O que faz | Status |
|---|---|---|
| `calcular_barras_erro_alturas.m` | barras de erro offline para todas as alturas, valida contra os agregados, gera `dados_barras_erro_<tipo>.dat`, figuras e CSV | ⚠️ o cálculo está em `analysis/error_bars.py`; faltam figuras, CSV-resumo e comando na CLI |
| `AMORTECIMENTO_064.m` | δ₁ pelo envelope exponencial do decaimento livre | ❌ |
| `ajustar_duffing.m` + `duffing_raizes.m` | ajuste [ε, γ₁] com resíduo implícito e multistart | ❌ |
| `DUFFING_FIT_V4.m` | Duffing em lote por altura, tabela + gráfico ε × h | ❌ |
| `FIT_EPS_ALTURAS.m` | ε por altura com critérios de validade e IC95 % (`nlparci`) | ❌ |
| `plot_fase_teorica.m` | fase teórica (eq. 4.8) × fase medida | ❌ |
| `ver_perfis_eta.m` | visualizador de η(x,t) | ❌ (fácil, lê o `.npz`; pode reaproveitar `viewer.py`) |
| `FIGURA_INTERFACE_4000.m` | figura do artigo (frames + superfície detectada) | ❌ |
| `plot_comparacao_paper_400.m` | X̂ da série 400 mm × dados do artigo (valores digitados no código) | ❌ |
| `OBTER_ROI_COMPLETO.m` | escolha interativa das ROIs e de y_ref | ❌ (útil para setups novos) |

### Legado: não portar

| `.m` | Motivo |
|---|---|
| `COD_IRPHE_V1_LEGACY.m`, `COD_IRPHE_V10_9.m`, `COD_IRPHE_V10_9_integ.m` | versões antigas do V12 |
| `DUFFING_FIT_V3.m`, `duffing_amplitude.m`, `calc_residuo.m` | substituídos por `ajustar_duffing` + `duffing_raizes` (V4) |
| `obter a roi.m` | substituído por `OBTER_ROI_COMPLETO.m` |
| `y_ref_override` (V12) | declarado e nunca usado |

---

## 3. Estrutura proposta para o pacote

O desenho atual (funções puras em `surface`/`dots`/`physics`, I/O em
`pipeline`/`video`, 0-based em tudo) é bom e deve ser mantido. Os módulos
novos entram assim:

```
src/slosh/
  config.py          (+ tipo_erro; um TOML por altura em configs/)
  video.py
  matlab_compat.py
  dots.py            (+ detect_dots_morph: detectar_dots.m)
  surface.py         (+ modo "canny", opcional)
  physics.py
  stats.py           NOVO: erro_media, picos_por_ciclo, phase_error_segments
  io.py              NOVO: gravação dos .dat/.npz (sai de pipeline.py) + leitura dos .dat
  pipeline.py        só orquestra o loop
  calibration/       NOVO pacote
    matlab.py        leitura dos .mat (o calibration.py atual)
    walls.py         calibrar_paredes + extrair_template_dot (cliques no matplotlib)
    decay.py         calibrar_por_decaimento
    store.py         calibração em JSON/NPZ próprio, com carimbo de ROI e realce
  plots/             NOVO
    per_video.py     F2, F3, F5, F5-Y, tanque, F8
    response.py      F4, F9, F10, F10-Y (com barras de erro)
    frame_view.py    MOSTRAR_FRAMES
    eta_viewer.py    ver_perfis_eta
  analysis/          NOVO: só lê .dat/.npz, nunca vídeo
    damping.py       AMORTECIMENTO_064
    duffing.py       ajustar_duffing, duffing_raizes, lote por altura, IC95 %
    phase_theory.py  plot_fase_teorica
    error_bars.py    calcular_barras_erro_alturas
  cli.py             slosh run | calibrar | plot | barras-erro | amortecimento | duffing
configs/
  064_0900.toml  064_1150.toml  064_1250.toml  064_1350.toml  064_1465.toml  064_4000.toml
```

Os parâmetros das outras alturas (listas de frequência e janelas t_inicio/t_final)
hoje só existem como blocos comentados no V12 e devem ir para esses TOML.

---

## 4. Ordem sugerida

1. ✅ (14/11) **Paridade com o V12 atual** (sem vídeo): `stats.py` (`erro_media`,
   `picos_por_ciclo`, erro da fase por segmentos), crista/vale por ciclo,
   colunas de erro nos `.dat`, `tipo_erro` no TOML. Validar contra
   `dados_barras_erro_std.dat`/`_sem.dat` e testar em `tests/`.
2. **TOML de todas as alturas** e a bateria completa de cada uma, comparada
   com `dados_brutos` (`tools/compare_matlab.py`).
3. **Gráficos** (`plots/`): é o que hoje obriga a voltar ao MATLAB depois de cada rodada.
4. **Análise** (`analysis/`): barras de erro offline, amortecimento, Duffing, fase teórica.
5. **Calibrações próprias** (`calibration/walls.py`, `decay.py`): é a última
   dependência do MATLAB. Validar regerando os `.mat` atuais.
6. **Fallbacks e ferramentas:** dots morfológicos, Canny, escolha de ROI,
   figura do artigo. (A visualização frame a frame foi feita em 18/11.)

## 5. Situação do ambiente

- (14/11) Criado `.venv` com `pip install -e ".[dev]"`; 20 testes passando.

---

## Atualização de 14/11/2026: paridade com o V12 de novembro

Feito: `stats.py` (`erro_media`, `picos_por_ciclo`),
`matlab_compat.findpeaks` (mesma regra de platô e de `MinPeakDistance` do
MATLAB, que descarta distâncias `<= d`; o `distance` do SciPy usa `< d`),
`physics.phase_segment_deviations`, `physics.semi_amplitude_samples`, crista/vale
por ciclo no pipeline, colunas de erro nos `.dat` agregados, `tipo_erro` no TOML
e `analysis/error_bars.py` + `tools/validar_barras_erro.py`.

Validação:

- **Sem vídeo, 6 alturas, 98 frequências, `std` e `sem`:** as barras
  recalculadas a partir das séries `.dat` do MATLAB batem com os
  `dados_barras_erro_*.dat` até a precisão do arquivo (máx. 5e-6° na fase,
  < 5e-7 p.p. no resto).
- **Com vídeo, 0960 completo:** os valores ficam a ≤ 0.03 p.p. do MATLAB. As
  barras de erro ficam a ≤ 0.018 p.p.; a maior diferença relativa é a do erro
  de X̂ (0.036 × 0.049), que depende de quais picos passam na proeminência.
- **Processamento por frame inalterado:** o código antigo e o novo dão séries
  idênticas nos mesmos frames, a menos da constante de DC.

Achados:

- **Dependência do ambiente.** O mesmo código, rodado num ambiente
  instalado em 14/11 (OpenCV 5.0.0, NumPy 2.5.4, SciPy 1.18.1), tem RMS de
  0.18 mm na série CM-x contra o MATLAB; a rodada de outubro tinha 0.05 mm.
  A suspeita é o decodificador de vídeo do OpenCV. Falta investigar e fixar as
  versões.
- **Viés do erro da fase.** Mesmo num sinal sem ruído o erro da fase não
  chega a zero (~1°): o `detrend` linear em segmentos de só 2 períodos tira
  parte do próprio cosseno. O efeito é igual no V12 e funciona como um "piso"
  da barra de erro.

---

## Atualização de 18/11/2026: visualização e nova rodada de teste

Feito: `viewer.py` (PARTE 5 do V12: líquido translúcido, paredes, perfil,
y_ref, centros, dots e CM), opções `--mostrar-frames` / `--passo-vis` e
`[visualizacao]` no TOML, teste `tests/test_viewer.py` (22 testes passando).

Rodada de ponta a ponta, 4000/0960, 1801 frames, calibração do MATLAB:

- Agregados iguais ao MATLAB dentro das barras de erro: Δφ −147.04° (MATLAB
  −147.04°), X̂ 4.834 % (4.831), crista 31.00 % (30.99), vale 16.01 % (16.04).
- Séries: tanque RMS 0.005 mm; CM-x RMS 0.18 mm (r = 0.99995), mesmo valor
  do ambiente de 14/11 (OpenCV 5.0.0, NumPy 2.5.4, SciPy 1.18.1). As
  diferenças se concentram em poucos frames (máx. 5 mm no CM-x; `amp dir`
  chega a 250 mm em um frame isolado).
- Tempo: ~200 ms/frame nesta máquina (leitura 107 ms, superfície 83 ms),
  cerca de 6 min por frequência.

Achados:

- **A escala px→mm não é calibrada.** Com `dist_dots_mm = NaN` no V12, todas
  as alturas usam o fallback 0.431034 mm/px (= 500/1160). As paredes clicadas
  dão 1143–1160 px, então a escala real difere em até 1.5 % (altura 1350) e o
  eixo x de η(x,t) (que assume paredes = 500 mm) não usa a mesma escala do
  eixo vertical. Proposta: `px_to_mm = w_tanque_mm / (offset_R_px − offset_L_px)`
  na calibração própria do Python.
- **`y_ref` é um escalar arredondado.** O perfil de repouso por coluna é
  calculado e descartado; uma câmera levemente inclinada vira falso ζ junto às
  paredes. Proposta: guardar o perfil de repouso por coluna.
- **Defeito de detecção visível na visualização:** em cristas íngremes junto
  à parede (ex.: 0960, frame 3000) o perfil afunda abaixo da crista real.
  Acontece igual no MATLAB (é do algoritmo, não do port).

---

## Atualização de 19/11/2026: gráficos

Feito: `plots.py` com as 10 funções `plot_*.m` (mesmos nomes, cores, rótulos,
limites e nomes de arquivo), estilo de eixos do MATLAB (limites alinhados aos
ticks, ticks para dentro e espelhados, rótulos sem zeros à direita, PNG de
875×656 px), geração automática no pipeline (`[saida] salvar_graficos`,
`prefixo_figuras`, `--sem-graficos`) e o comando `slosh plot`, que refaz tudo
a partir dos `.dat` (aceita os do MATLAB, com ou sem colunas de erro).
`tests/test_plots.py`: 25 testes passando.

Conferido contra os PNG do MATLAB da altura 4000 (`slosh plot --dados
dados_brutos`): mesmos 112 arquivos e mesmos dados; as curvas de resposta com
barras de erro foram conferidas com `dados_barras_erro_std.dat` (4000 e 1465).
Diferença que sobra: fonte Arial no lugar da Helvetica do MATLAB.
