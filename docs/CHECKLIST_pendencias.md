# Checklist — pendências do slosh-python

Marque com `[x]` ao concluir.

## Detecção / física
- [x] **4. Investigar a queda do V_drop na parede (0960, frames ~3000–3200)** — era só o primeiro frame (a busca centrada no repouso não alcançava a crista); agora o primeiro frame busca na ROI inteira.
- [x] **5. Comando `slosh filters`** — ranking automático de filtros/decoders por vídeo (base para a escolha por ML): nota 0–1 = cobertura × suavidade × contraste × estabilidade × concordância; tabela por vídeo, ranking geral, `--csv`.

## Projeto
- [ ] **13. Vídeo de exemplo + CI** — vídeo curto no repositório e testes automáticos no GitHub.

## Damping / Duffing
- [x] **25. `forcing_pct = 0.64` nas configs da série 0,64 %** — presente nas 6 configs (0,64 % de 500 mm = 3,2 mm).

## Experimento (não corrigir na análise)
- [ ] **Refazer a série 146,5 mm** — a frequência medida no tanque é 1,0071 × Ω·f₁(146,5) em todos os vídeos (= f₁ de 150 mm): erro na programação do hexapod. A análise usa os valores nominais, sem correção.
- [ ] **Conferir o vídeo 1110 do 135 mm** — frequência medida no tanque corresponde a Ω ≈ 1,098 (rótulo trocado ou regulagem diferente?).

## Sugeridas antes, ainda não decididas
- [x] **26. Parar / fechar sem erros** — nenhum vídeo fica em "Running" (erro fora de um vídeo ou pool quebrado → Stopped/Failed + traceback no Log); Stop conferido antes/depois de abrir o vídeo (também nos processos filhos); status "Stopped — restarts from the beginning"; replay marca "· stopped (partial)"; ao fechar, perguntas antes de parar e espera sem travar a janela.
- [x] **27. Independência do MATLAB** — `scale_from` padrão `"walls"` (`auto` = dots ou walls, nunca o 0,431034 fixo); os `.mat` não são mais usados para processar (só comparação em `slosh calibrate` e `--walls-from-mat`). As 5 profundidades precisam de `slosh calibrate` antes de processar.
- [ ] **28. Recalibrar as paredes do 064_4000 com o slosh** — o `calibration.json` atual tem paredes do `offsets_paredes.mat` e escala fixa 0,431034.
- [ ] **29. Compilar o manual LaTeX** — não há TeX nesta máquina.

## Usuário sem configuração
- [x] **33. Salvar mostra todos os erros de uma vez** — todas as células erradas de todas as linhas de Runs + tudo o que o `load_config` encontra (chave faltando, valor fora do intervalo), numa lista sob o formulário e numa única mensagem. `load_config` reúne todos os problemas (`ConfigError.errors`), então `slosh run`/`doctor` também.

## Manual
- [x] **34. Manual acessível da Home** — *Manual (PDF)* no cartão de boas-vindas, *Manual* na barra da pasta, *Help → Manual* (F1). Procura `$SLOSH_MANUAL` → `docs/manual/slosh_manual.pdf` → `src/slosh/docs/` (pacote); sem PDF, explica onde colocar/como compilar. **Falta só colocar o PDF compilado em `docs/manual/`.**
- [x] **35. Ajuda por página** — "?" no canto da barra de menus (segue a página mostrada), *Help → This page in the manual* (Shift+F1) e "?" na biblioteca. hyperref `destlabel=true`: cada `\label{sec:gui-…}` é um destino nomeado do PDF; o leitor padrão é aberto na seção quando sabe (Edge/Chrome/Firefox, Acrobat, SumatraPDF, Evince, Okular), senão abre no início e a barra de status diz a seção. **Conferir com o PDF compilado.**

## Mais sugestões para a Home
- [x] **36. Progresso do experimento** — faixa na Home: Configuration ✓ → Calibration ✓ → Processed 12/18 → Damping → Duffing, lida do disco (config cujos vídeos estão na pasta, `calibration.json` conferido, séries CM no data, `damping_*.dat`, `duffing_fit.dat`); verde feito, âmbar a terminar, azul a fazer, cinza ainda não possível; dica diz o que falta; clique abre a aba com a config da pasta (sem config → guia).
- [x] **37. Colunas de estado na tabela** — *Config* (✓ run da config da pasta; vídeo de decaimento ✓ = processado em Damping; *not in config*; — sem config) e *Result* (data da série CM no data, ou —; dica com o arquivo). Ordenáveis, cores do tema, relidas quando um resultado é salvo.
- [x] **38. Menu do botão direito nas linhas** — age sobre a seleção (clique fora dela seleciona só aquela linha): *Process* (= botão Process; decaimento → Damping), *Show in Results* (`.dat`, pastas e a pasta data dos vídeos com resultado; cinza se não há o que plotar), *Open in file explorer* (arquivo selecionado no Explorer/Finder; Linux abre a pasta), *Copy path* (Ctrl+Shift+C, um caminho por linha).
- [x] **39. Arrastar e soltar** uma pasta na janela para abri-la — de qualquer página (menos Results, onde soltar acrescenta dados aos gráficos) a pasta abre na Home; um arquivo solto abre a pasta dele com o arquivo selecionado; a barra de status mostra *Drop to open …* durante o arraste.
- [x] **40. Pastas recentes com resumo** — nº de vídeos, processados x/y, última abertura. — Segunda linha em cada pasta do cartão de boas-vindas (*18 videos + free decay · processed 18/18 ✓ · opened today 14:02*), gravada nas configurações quando a Home mostra a pasta (e quando um resultado é salvo com ela aberta); o cartão não varre as pastas, abre na hora; dica com a configuração e quando foi lido. Subpastas navegadas não entram.
- [ ] **41. Estimativa de tempo** — para os vídeos selecionados, tempo previsto de processamento (a partir do `slosh bench`) e espaço em disco.
- [x] **42. Nomes fora do padrão** — avisar sobre vídeos que não seguem `<prefixo>_<freq>.mp4` (não entram em nenhuma config). Renomear só com confirmação, porque mexe nos arquivos do usuário. — Aviso acima da tabela e *name outside pattern* na coluna Config (sem código, código mal escrito `exp-0970`/`exp_960`/`exp_0.97`/`1000D`, sufixo `_2`/` (1)`, outro prefixo ou formato que o da série — padrão da config da pasta, senão o dos outros vídeos). *Rename to the pattern…* (botão e menu do botão direito): nome proposto só quando é inequívoco e livre, palpites desmarcados, editável; nome ocupado/inválido/fora do padrão não pode ser marcado; nada é renomeado antes de *Rename N videos*, nunca substitui arquivo.

## Análise de rotação
- [ ] **43. Posição do tanque para a defasagem CM × tanque** — hoje é o movimento horizontal do ponto médio dos dots. Decidir se deve ser a translação do pivô (ou do centro do tanque), o que importa para a matriz de acoplamento com rotação + translação. Exigiria a posição do pivô na configuração (ex.: opção `pivot_mm`). Pode ficar para uma próxima etapa.

## UI/UX (brainstorm de 01/12/2026, ainda não decidido)
### Enquanto processa
- [x] **44. Aviso ao terminar** — notificação do Windows ("18 vídeos processados, 1 falhou") e progresso no ícone da barra de tarefas. — Caixa *Notify* na barra de baixo: com a janela fora de foco, notificação do sistema (título conforme terminou / falhou / parou / erro; "N videos processed, M failed · K with quality warnings"; clique traz a janela) e o botão da barra de tarefas pisca. Progresso da fila no botão da barra de tarefas (ITaskbarList3 via ctypes, sem pacote novo; amarelo pausado, vermelho após falha; nada fora do Windows). `gui/notify.py`.
- [x] **45. Tempo restante da fila inteira** — não só do vídeo atual. — Frames que faltam (resto dos vídeos rodando + janelas dos que esperam, no fps dos vídeos) ÷ soma das velocidades dos vídeos rodando (vale para o modo paralelo). Na linha acima da fila (*about 12:30 left*), em *Information → Queue* (com a hora prevista do fim) e na barra *Queue*. `jobs.queue_time_left`. **A estimativa antes de começar (Home, item 41) continua pendente.**
- [x] **46. Resumo ao fim da fila** — cartão com X̂ por frequência, vídeos com aviso (dots reconstruídos, NaN no η, frames rejeitados) e botão *Ver em Results*. — Janela não modal ao fim da fila: vídeo, Ω, status, X̂, Δφ, Ŷ (θ̂ com rotação), tempo, avisos ou erro (linhas coloridas); *Show in Results*, *Copy table* (TSV para planilha). Não abre após *Stop*; pode ser desligada na própria janela; botão *Summary* na barra reabre. `gui/summary.py`.
- [x] **47. Avisos de qualidade durante o processamento** — selo amarelo na fila quando, por exemplo, mais de 5 % dos frames têm dot reconstruído ou a superfície se perde. — Flags por frame no pipeline (`slosh/quality.py`): dot reconstruído (limite 5 %), nenhum dot/posição mantida (1 %), superfície perdida (5 %), perfil anterior mantido pelo temporal check (5 %); nada antes de 60 frames. ⚠ na fila ao vivo e depois (*Done ⚠*, motivos na dica), linha *Quality* em *Information*, avisos no Log e em `VideoResult.quality`. Não muda os resultados.

### Ler os resultados
- [x] **48. Da curva de resposta para o vídeo** — clicar num ponto de X̂ × Ω abre aquela frequência: série temporal, replay e η. — Clique num ponto de qualquer curva de resposta → menu da frequência: séries CM X / CM Y / tanque, laço de histerese, η(x, t), *Replay in Processing* (vídeos processados nesta sessão, com resultados naquela pasta) e *Open the video* (player do sistema). Botão *← back* volta à curva. `ProcessingPage.replay_index / show_replay / video_of`.
- [x] **49. Gráfico espaço-tempo do η** em Results, a partir do `eta_profile_<f>.dat` / `.npz` (combina com a feature dos etas). — Vista *Free surface η(x, t) — space-time*: mapa ξ × t colorido por ζ = η − h (RdBu, escala no percentil 99), lido do `result_<f>.npz` (ξ em mm, t em s) ou do `.dat` slosh/MATLAB (ξ/largura; t da janela do CM). Hover dá ξ, t, ζ, η. `gui/results_eta.py`. Conferido no 064_4000/0960: h = 400,3 mm, paredes em oposição de fase (correlação −0,98).
- [x] **50. Comparar duas séries lado a lado** (ex.: 146,5 × 150 mm, Python × MATLAB), com a diferença calculada, não só sobreposta. — *Difference to* + conjunto de referência: painel abaixo com curva − referência (mesma frequência e sub-curva; tabela externa contra a única curva da referência), referência interpolada no x da outra sem extrapolar, barras √(e₁² + e₂²); média, rms (e % da referência) e máx |Δ| abaixo do gráfico; vai junto no *Save figure*. `gui/results_compare.py`.
- [x] **51. Exportar figura com predefinição de publicação** — tamanho de coluna de artigo, fontes LaTeX, PDF/SVG. — *Save figure…* abre presets (tela/relatório; artigo 1 coluna 8,6 cm e 2 colunas 17,8 cm; tese 15 cm; slides 16:9) com largura/altura em cm, fonte (sans, *LaTeX look* = Computer Modern sem precisar de TeX, Times) e tamanho, formato (PDF/SVG/EPS com texto como texto, PNG com dpi), título, legenda, zoom; editar vira *Custom*, última escolha lembrada; marcadores/linhas afinam em figura estreita. `gui/figure_export.py`.

### Configuração e calibração
- [x] **52. Validação visual da calibração** — paredes, dots, linha d'água e escala sobre o primeiro frame, com selo "ok / suspeito" (ex.: calibração vinda do MATLAB, item 28). — `slosh/calcheck.py`: arquivos (paredes do MATLAB, escala fixa/dots vs paredes > 0,5 %, ROIs/realce incompatíveis) e frame (parede > 3 px, distância entre dots ± 4 px, água parada > 6 px de y_ref; deslocamento do tanque descontado). Página Calibration: desenho da calibração em uso (azul escuro) + o que o frame mostra (verde), selo *ok / suspect* no topo e motivos sob o título; chip da Processing com o mesmo veredito (só arquivos). No 064_4000 real: *suspect* só pelas paredes do MATLAB (item 28); paredes vistas a 1–2 px.
- [x] **53. Desfazer/refazer** (Ctrl+Z) na Configuração e na Calibração. — `gui/history.py` (estados do formulário, sem Qt) + botões ↶ ↷ e Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z. Configuração: cada campo, ROI desenhada, célula das runs, cópia de outra série; desfazer até o arquivo salvo tira o *Save •*. Calibração: cada clique e cada escolha. Num campo de texto/número o Ctrl+Z desfaz primeiro a digitação dele.
- [x] **54. O que mudou desde o último processamento** — ao alterar um parâmetro, mostrar os vídeos desatualizados e oferecer *reprocessar só esses*. — `slosh/provenance.py`: cada `result_<f>.npz` guarda as configurações usadas (ROIs, janela, tanque, filtro/detecção, decoder, centro, análises, barras de erro, impressão digital da calibração, se foi só um teste com poucos frames). Processing: *Not selected · outdated* com o que mudou, chip *N videos outdated — tick them*, botão *Outdated (N)*. Resultados antigos sem registro não são julgados.
- [x] **55. Predefinições por série** — "nova profundidade a partir da 4000": copia ROIs e filtros e pede só o que muda. — Configuração nova ainda não salva: barra *Start from an existing series* (série + profundidade + *Copy its settings*). Copia tanque, ROIs, detecção, leitura, saídas e escolhas de calibração; mantém nome, vídeos e pasta de resultados; runs = frequências dos vídeos novos com as janelas da base (novas listadas, ausentes relatadas); nunca copia a calibração. Ctrl+Z desfaz. `gui/new_series.py`.

### Navegação e fluidez
- [x] **56. Paleta de comandos** (Ctrl+K) — digitar "0960", "damping" ou "calibrar" e ir direto ao lugar. — `gui/commands.py`: páginas, menus, Start/Stop, botões de seleção, gráficos da Results e, para cada vídeo da configuração, fila / série CM X / η(x, t) / replay / vídeo; pastas recentes e configurações. Sem acento nem caixa, palavras em português e francês. Menu *Go*.
- [x] **57. Barra lateral como guia de etapas** — ✓/⚠/○ em cada etapa (mesma informação da faixa de progresso da Home); o que ainda não é possível fica desabilitado, com explicação. — ✓ / ⚠ / ○ / – com cores e o motivo na dica (*Processing 12/18*); relido a cada resultado, calibração ou configuração salvos, em qualquer página. **Decisão:** o passo impossível fica cinza mas ainda clicável (a página explica o que falta; desabilitar quebraria *Create a configuration* da Processing). Ctrl+1…7 vão às páginas.
- [x] **58. Lembrar onde parou** — reabrir na última pasta e página, e Results com os mesmos gráficos. — Ao fechar: página, pasta da Home e Results (entradas com nome, cor e colunas de tabela, gráfico, frequências marcadas, opções). Reabertos no início (não quando uma pasta é passada na linha de comando); o que não existe mais é citado na barra de status.
- [x] **59. Lista de atalhos** (Ctrl+/). — *Help → Keyboard shortcuts*, por página, com filtro (`gui/shortcuts.py`); um teste confere a lista contra os atalhos definidos. Ctrl+Q passa a sair também no Windows (o padrão do Qt lá é vazio).

### Erros e confiança
- [ ] **60. Mensagens de erro com ação** — em vez de só traceback no Log: "vídeo 1110 não abriu — [abrir no explorador] [tentar outro decoder] [pular]".
- [ ] **61. Histórico de processamentos** — quem rodou o quê, quando, com qual configuração e versão do slosh (reprodutibilidade de artigo).
- [ ] **62. Selo "comparado com o MATLAB"** em Results quando houver dados do MATLAB na pasta, com a diferença rms.

### Acessibilidade e alcance
- [ ] **63. Interface em português e francês** (`QTranslator`); hoje só inglês.
- [ ] **64. Tamanho de fonte ajustável** e paleta amigável para daltonismo nos gráficos de sobreposição.
