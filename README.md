# slosh

Análise de *sloshing* por visão computacional. A partir de vídeos de um tanque
retangular oscilado horizontalmente, o `slosh`:

- rastreia o movimento do tanque por dois marcadores (*dots*) na parede;
- detecta a superfície livre do líquido coluna a coluna, em cada frame;
- calcula o centro de massa (CM) do líquido, horizontal e vertical;
- mede amplitudes de cristas e vales, a amplitude do CM e a defasagem
  entre o CM e o forçamento, com barras de erro;
- grava tudo em arquivos de texto (`.dat`) e em `.npz` (NumPy).

A metodologia segue Bäuerlein & Avila (2021), *J. Fluid Mech.* 925, A22
(referência no fim).

---

## Começo rápido: interface gráfica

**Você só precisa ter o [Python 3.10 ou mais novo](https://www.python.org/downloads/)
instalado.** No Windows, marque a opção *"Add python.exe to PATH"* durante a
instalação do Python.

1. Baixe o projeto: botão verde **Code → Download ZIP** no GitHub (e extraia),
   ou `git clone https://github.com/gabrielbguimafr/irphee_sloshing_computer_vision.git`.
2. Abra a interface:

   | Sistema | Como abrir |
   |---|---|
   | **Windows** | dê **dois cliques em `INICIAR_INTERFACE.bat`** |
   | **Linux / macOS** | no terminal, dentro da pasta do projeto: `bash iniciar_interface.sh` |

Na **primeira vez** o lançador prepara tudo sozinho: cria o ambiente Python
(pasta `.venv`) e instala o programa e a interface. Isso leva alguns minutos e
precisa de internet. **Nas vezes seguintes a janela abre direto**, em cerca de
um segundo e sem janela de console.

Dica: arraste a pasta de um ensaio **sobre o `INICIAR_INTERFACE.bat`** para a
interface já abrir nela.

**O que a interface faz hoje:** a página inicial abre a pasta de um ensaio e
mostra o que há nela — os vídeos de frequência (com Ω), o vídeo de decaimento,
a calibração e os resultados —, com filtro por tipo, busca e pré-visualização
(primeiro quadro e metadados do vídeo, valores da calibração, conteúdo dos
`.dat`, figuras). As etapas seguintes (configuração, calibração, processamento
e resultados) estão em desenvolvimento; até lá, o processamento é feito pela
linha de comando (seções abaixo).

O tema padrão é o escuro; em **Exibir → Tema** dá para escolher claro ou
seguir o tema do sistema (a escolha fica salva).

**Se algo der errado:**

| Situação | Solução |
|---|---|
| "Não encontrei o Python 3.10 ou mais novo" | instale o Python (link acima) marcando *Add python.exe to PATH* |
| Erro durante a primeira instalação | confira a internet, apague a pasta `.venv` e abra o lançador de novo |
| Quer forçar uma reinstalação | apague a pasta `.venv` e abra o lançador |
| Erro inesperado com a interface aberta | aparece numa janela com os detalhes; o programa continua aberto |

---

## Instalação manual (linha de comando)

Para quem vai usar o processamento pela linha de comando ou desenvolver.
Se você já usou o lançador acima, o ambiente `.venv` já existe: pule para
"ative o ambiente virtual".

Requer **Python 3.10 ou mais recente**.

```bash
git clone https://github.com/gabrielbguimafr/irphee_sloshing_computer_vision.git
cd irphee_sloshing_computer_vision
python -m venv .venv
```

Ative o ambiente virtual:

```bash
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate
```

Instale o pacote:

```bash
pip install -e .
```

Isso instala as dependências (NumPy, SciPy, OpenCV, Matplotlib) e o comando
`slosh`. Para conferir:

```bash
slosh --help
```

Para desenvolver, instale também o `pytest` e rode os testes. Eles usam imagens
sintéticas e não precisam de vídeo:

```bash
pip install -e ".[dev]"
pytest
```

A interface também pode ser instalada e aberta manualmente, com o ambiente
ativado:

```bash
pip install -e ".[gui]"
slosh-gui
```

(ou `slosh gui <pasta>`, ou `python -m slosh.gui <pasta>`).

---

## Uso rápido

```bash
slosh run configs/meu_ensaio.toml                    # todas as frequências
slosh run configs/meu_ensaio.toml --freq 0960 0970   # só algumas
slosh run configs/meu_ensaio.toml --max-frames 300   # teste rápido
slosh run configs/meu_ensaio.toml --mostrar-frames   # janela com a detecção frame a frame
slosh plot configs/meu_ensaio.toml                   # refaz os gráficos a partir dos .dat, sem vídeo
```

Com `--mostrar-frames` abre uma janela que acompanha a detecção: líquido em
cor translúcida, perfil detectado (vermelho), linha de repouso (laranja),
paredes, centro do tanque, dots rastreados e o centro de massa (ponto azul).
Teclas: **espaço** pausa/continua, **→** avança um frame quando pausado,
**q** fecha a janela (o processamento continua). Desenhar custa tempo; use
`--passo-vis 3` para desenhar 1 a cada 3 frames.

Antes de rodar você precisa de três coisas, descritas nas seções abaixo:

1. os **vídeos** do ensaio;
2. os **arquivos de calibração** do setup;
3. um **arquivo de configuração** (`.toml`).

---

## 1. Vídeos

Um vídeo por frequência de excitação, com a frequência no nome do arquivo:

```
ensaio/
├── 064_4000_0900.mp4
├── 064_4000_0910.mp4
└── ...
```

A frequência é escrita como **Ω × 1000** com 4 dígitos, onde Ω = f / f₁ é a
frequência adimensional (`0950` → Ω = 0,950). A frequência natural f₁ é
calculada pelo programa a partir da largura do tanque e da altura d'água.

O setup de filmagem precisa ter:

- câmera fixa, enquadrando o tanque de frente;
- contraste entre o líquido e o ar (líquido colorido e/ou iluminação de fundo);
- dois dots escuros na parede do tanque, visíveis durante todo o ensaio.

---

## 2. Calibração

A calibração diz ao programa onde ficam as paredes do tanque, onde está a
linha d'água em repouso, qual é a escala (mm por pixel) e como são os dots.
Ela é feita **uma vez por setup** e lida de dois arquivos:

> **Limitação atual:** a calibração ainda é gerada pelas rotinas MATLAB
> originais do projeto (`calibrar_paredes.m` e `calibrar_por_decaimento.m`).
> O port para Python está no roadmap. Enquanto isso, qualquer ferramenta que
> grave os campos abaixo num `.mat` funciona, por exemplo
> `scipy.io.savemat`.

**`offsets_paredes.mat`**

| Campo | Significado |
|---|---|
| `offset_L_px` | distância (px) do centro do tanque até a parede interna **esquerda** (negativa) |
| `offset_R_px` | distância (px) do centro até a parede interna **direita** (positiva) |

**`calibracao_decaimento.mat`** (pixels em convenção 1-based, como no MATLAB)

| Campo | Significado |
|---|---|
| `y_ref_local` | linha da superfície em repouso, dentro da ROI |
| `ref_centro_global` | coluna global do centro do tanque em repouso |
| `px_to_mm_calib` | escala (mm/px) |
| `ref_cx_L_rest`, `ref_cy_L_rest`, `ref_cx_R_rest`, `ref_cy_R_rest` | posição dos dois dots em repouso, dentro da ROI dos dots |
| `template_L`, `template_R` | recorte de imagem de cada dot, usado no *template matching* |
| `cal_y_dot_min`, `cal_y_dot_max`, `cal_x_dot_min`, `cal_x_dot_max` | *(opcional)* ROI dos dots usada na calibração |
| `cal_usar_realce_dot` | *(opcional)* se o realce dos dots estava ligado |

Quando os campos opcionais existem, o programa confere se a ROI dos dots e o
realce da configuração são os mesmos da calibração. Se não forem, ele para com
um erro em vez de produzir resultados errados.

---

## 3. Arquivo de configuração

Cada série de ensaios tem um arquivo TOML. Copie o exemplo e edite:

```bash
cp configs/exemplo_064_4000.toml configs/meu_ensaio.toml
```

Caminhos relativos são resolvidos a partir da pasta do próprio `.toml`. As ROIs
usam pixels **1-based e inclusivos**, a mesma convenção dos visualizadores de
imagem e do MATLAB.

```toml
nome = "meu_ensaio"

[caminhos]
video                 = "../dados/064_4000_{freq}.mp4"   # {freq} é substituído por 0900, 0910...
saida_dados           = "../dados/resultados"
calibracao_decaimento = "../dados/calibracao_decaimento.mat"
offsets_paredes       = "../dados/offsets_paredes.mat"

[tanque]
largura_mm     = 500     # largura interna
altura_agua_mm = 400     # altura d'água em repouso

[roi]          # janela (px) que contém a superfície livre
y_min = 990
y_max = 2000
x_min = 380
x_max = 1580

[roi_dots]     # faixa (px) que contém os dois dots
y_min = 1848
y_max = 1951
x_min = 380
x_max = 1580

[ensaios]      # uma entrada por vídeo, na mesma ordem nas três listas
freq     = ["0900", "0910", "0920"]
t_inicio = [  40,     40,     40  ]   # início do regime estacionário (s)
t_final  = [  90,     90,     90  ]   # fim do regime estacionário (s)
```

### Opções

| Seção / chave | Padrão | O que faz |
|---|---|---|
| `[deteccao] modo_filtro` | `"V_drop"` | critério de detecção da superfície (tabela abaixo) |
| `[deteccao] janela_busca` | `200` | meia-altura (px) da busca em torno da superfície do frame anterior |
| `[deteccao] y_max_busca` | `808` | linha (px, dentro da ROI) abaixo da qual não se procura a superfície; evita o fundo do tanque |
| `[deteccao] margem_parede_px` | `2` | colunas ignoradas junto a cada parede (menisco) |
| `[deteccao] usar_realce_dot` | `false` | realce dos dots para cenas de baixo contraste; precisa ser igual ao da calibração |
| `[deteccao.y_max_busca_freq]` | — | `y_max_busca` específico por frequência, ex.: `"0950" = 555` |
| `[roi_x_freq]` | — | ROI horizontal reduzida por frequência, ex.: `"0950" = [400, 1560]` |
| `[leitura] modo` | `"seek"` | `"seek"` pula direto para `t_inicio` (rápido); `"sequencial"` decodifica desde o início |
| `[saida] salvar_eta` | `true` | grava o perfil completo η(x, t) |
| `[saida] tipo_erro` | `"std"` | barras de erro: `"std"` (dispersão ciclo a ciclo) ou `"sem"` (erro padrão da média) |
| `[caminhos] saida_imagens` | = `saida_dados` | pasta de figuras |
| `[saida] salvar_graficos` | `true` | gera as figuras `.png` (desligue com `--sem-graficos`) |
| `[saida] prefixo_figuras` | `"064"` | entra no nome das figuras por vídeo, ex.: `movimento_cm_064_0960.png` |
| `[visualizacao] mostrar_frames` | `false` | abre a janela frame a frame (o mesmo que `--mostrar-frames`) |
| `[visualizacao] passo` | `1` | desenha 1 a cada N frames (o mesmo que `--passo-vis`) |

**Modos de detecção da superfície**

| `modo_filtro` | Quando usar |
|---|---|
| `V_drop` | líquido mais escuro que o ar (ex.: iluminação âmbar) |
| `S_rise` | iluminação branca e líquido saturado (colorido) |
| `RG_rise` | líquido magenta/púrpura sobre fundo cinza |
| `M_rise` | líquido magenta sobre fundo creme |
| `M_zero_cross` | igual ao `M_rise`, mais robusto com sloshing forte e *run-up* nas paredes |

**Como escolher `t_inicio` e `t_final`:** use só o trecho em que a oscilação
já está estável (sem o transitório de partida). Todas as médias e barras de
erro são calculadas nessa janela.

---

## 4. Saídas

Tudo vai para `[caminhos] saida_dados`. Os `.dat` são texto puro (colunas
separadas por espaço) e abrem com `numpy.loadtxt`, Excel, MATLAB etc.

### Curvas de resposta (uma linha por frequência)

| Arquivo | Colunas |
|---|---|
| `dados_cm_total_percent.dat` | Ω, X̂ (%), erro |
| `dados_cm_y_total_percent.dat` | Ω, Ŷ (%), erro |
| `dados_superficie_percent.dat` | Ω, crista, vale, altura da onda, erro da crista, erro do vale (% de w) |
| `dados_fase.dat` | Ω, defasagem CM–tanque (°), erro |
| `dados_media_maior_menor.dat` | Ω, crista (mm), vale (mm) |
| `dados_media_altura.dat` | Ω, altura da onda (mm), altura da onda (% de w) |
| `dados_media_deslocamento_cm.dat` / `_cm_y.dat` | Ω, deslocamento médio do CM (mm) |

Convenções:

- **X̂**: semi-amplitude do CM horizontal dividida pela largura `w` do tanque.
- **Ŷ**: semi-amplitude do CM vertical dividida pela altura d'água `h`.
- **Crista / vale**: média do pico de cada ciclo de excitação, divididos por `w`.
- **Defasagem**: ≈ 0° bem abaixo da ressonância, −90° na ressonância e
  ≈ −180° bem acima.
- **Erro**: conforme `tipo_erro`. `std` é a dispersão de ciclo para ciclo;
  `sem` é a incerteza da média (`std / √N`, com N = número de ciclos).

### Séries temporais (um arquivo por frequência `<f>`)

| Arquivo | Colunas |
|---|---|
| `dados_movimento_cm_<f>.dat` | tempo (s), CM horizontal (mm) |
| `dados_movimento_cm_y_<f>.dat` | tempo (s), CM vertical (mm) |
| `dados_movimento_tanque_<f>.dat` | posição do tanque (mm) |
| `dados_amp_lr_<f>.dat` | tempo (s), elevação de maior módulo na metade esquerda e na direita do tanque (mm, com sinal) |
| `dados_cristas_vales_<f>.dat` | tempo (s), crista (% de w), vale (% de w) |
| `dados_eta_perfil_<f>.dat` | perfil completo η(x, t), veja abaixo |
| `resultado_<f>.npz` | todas as séries e resultados acima, num único arquivo |

Fora da janela `[t_inicio, t_final]` as séries valem `NaN`.

**Perfil η(x, t)** — registrado no referencial do tanque, como se ele
estivesse parado:

- cada **linha** é uma posição x, de 0 (parede esquerda) até a largura do
  tanque (parede direita), com cerca de um ponto por pixel;
- cada **coluna** é um frame da janela estacionária;
- o valor é a altura total da água a partir do fundo (mm);
- `NaN` onde não há detecção (menisco junto às paredes).

### Gráficos

Gerados em `[caminhos] saida_imagens` ao fim de cada vídeo. As curvas de
resposta são refeitas a cada frequência, então dá para acompanhá-las crescendo
durante a bateria.

| Arquivo | Conteúdo |
|---|---|
| `amp_<p>_freq_<f>_picos.png` | elevação nas metades esquerda e direita × tempo |
| `amp_<p>_freq_<f>_maior_menor.png` | cristas e vales (% de w) × tempo |
| `movimento_cm_<p>_<f>.png` | CM horizontal × tempo |
| `movimento_cm_y_<p>_<f>.png` | CM vertical × tempo |
| `movimento_tanque_<p>_<f>.png` | posição do tanque × tempo |
| `fase_ciclo_<p>_<f>.png` | ciclo CM × posição do tanque |
| `amplitude_superficie_omega.png` | cristas e vales × Ω, com barras de erro |
| `diagrama_fase_bode.png` | defasagem × Ω, com barras de erro |
| `amplitude_cm_omega.png` | X̂ × Ω, com barras de erro |
| `amplitude_cm_y_omega.png` | Ŷ × Ω, com barras de erro |

`<p>` é o `prefixo_figuras` e `<f>` a frequência.

`slosh plot` refaz todas as figuras a partir dos `.dat` salvos, sem processar
vídeo. Com `--dados PASTA` ele lê outra pasta de resultados (inclusive com os
`.dat` sem colunas de erro); `--saida PASTA` muda o destino; `--freq` limita as
figuras por vídeo; `--so-resposta` gera só as quatro curvas de resposta.

As funções também podem ser usadas direto em Python, com quaisquer arrays:

```python
from slosh import plots
plots.plot_curva_cm(omega, x_hat, f1_hz, "figuras/", erro=erro_x_hat)
```

### Lendo os resultados

```python
import numpy as np

r = np.load("resultados/resultado_0960.npz")
print(r["fase_graus"], "±", r["erro_fase_graus"])

eta = r["eta"]        # [posição x, frame], mm
x   = r["xi_mm"]      # eixo x (mm), 0 = parede esquerda
t   = r["tempo"]      # s
```

---

## 5. Problemas comuns

| Sintoma | Causa provável / solução |
|---|---|
| `Calibração INCOMPATÍVEL com a ROI dos dots` | `[roi_dots]` diferente da usada na calibração: corrija a ROI ou recalibre |
| `Realce do dot INCOMPATÍVEL` | `usar_realce_dot` diferente do da calibração |
| `ensaios.freq, t_inicio e t_final precisam ter o mesmo tamanho` | as três listas de `[ensaios]` têm tamanhos diferentes |
| `TOMLDecodeError: Invalid statement (at line 1, column 1)` | o `.toml` foi salvo em UTF-8 **com BOM** (comum no PowerShell 5.1). Salve como UTF-8 sem BOM |
| Superfície "mergulha" até o fundo do tanque | reduza `y_max_busca` ou defina `y_max_busca_freq` para aquela frequência |
| Superfície errada junto às paredes | aumente `margem_parede_px` |
| Vídeo não abre | confira o padrão `video` e o codec; o OpenCV precisa conseguir decodificar o arquivo |
| Processamento lento | teste primeiro com `--max-frames 300` e uma frequência (`--freq`) |

---

## Organização do código

```
INICIAR_INTERFACE.bat   lançador da interface no Windows (dois cliques)
iniciar_interface.sh    lançador da interface no Linux / macOS
src/slosh/
  cli.py            comando `slosh`
  config.py         leitura do arquivo .toml
  calibration.py    leitura e validação da calibração
  video.py          leitura dos vídeos
  dots.py           rastreamento do tanque pelos dots (template matching)
  surface.py        detecção e filtragem do perfil da superfície livre
  physics.py        frequência natural, CM, amplitudes e defasagem
  stats.py          barras de erro e picos por ciclo
  pipeline.py       processamento de cada vídeo e gravação das saídas
  viewer.py         janela de visualização frame a frame
  plots.py          gráficos por vídeo e curvas de resposta
  gui/              interface gráfica (PySide6): scan.py é a lógica, sem Qt
  matlab_compat.py  equivalentes numéricos exatos de funções do MATLAB
  analysis/         análises a partir dos .dat, sem vídeo
tests/              testes com imagens sintéticas
configs/            exemplos de configuração
```

Todo o pacote usa índices **0-based**. A conversão a partir da convenção 1-based
das ROIs e da calibração acontece só em `config.py` e `calibration.py`.

---

## Roadmap

- Calibração interativa em Python (fim da dependência do MATLAB).
- Processamento de várias frequências em paralelo.
- Precisão sub-pixel e suavização temporal na detecção da superfície.
- Ajuste do modelo de Duffing às curvas de resposta.
- Vídeo curto de exemplo e integração contínua rodando os testes.

## Contribuindo

Veja [CONTRIBUTING.md](CONTRIBUTING.md).

## Licença

[MIT](LICENSE).

## Referência

Bäuerlein, B. & Avila, K. (2021). *Phase lag predicts nonlinear response maxima
in liquid-sloshing experiments.* Journal of Fluid Mechanics, 925, A22.
https://doi.org/10.1017/jfm.2021.576
