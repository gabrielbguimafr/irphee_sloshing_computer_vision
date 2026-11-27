# Checklist — pendências do slosh-python

Marque com `[x]` ao concluir.

## Interface
- [x] **1. Página de Calibration na GUI** — paredes, dots (com snap), escala pelas paredes/dots/fixa, y_ref detectado ou marcado à mão, execução em thread, salvar + gravar [calibration] no .toml.
- [x] **2. Exportar o replay como vídeo** — botão 💾 na barra do replay e File → Export replay… (Ctrl+E); .mp4 H.264 ou PNG do frame. Testado na interface real.
- [x] **3. Teste real das telas novas** — Configuration, ROI view, ⓘ, painéis, replay e exportação testados na janela real (25/11/2026); 6 problemas encontrados e corrigidos.

## Detecção / física
- [ ] **4. Investigar a queda do V_drop na parede (0960, frames ~3000–3200)**.
- [ ] **5. Comando `slosh filters`** — ranking automático de filtros/decoders por vídeo (base para a escolha por ML).
- [x] **6. Fallback por blob no DotTracker** — calibração sem template agora é processável (blob); quando o template perde os dois dots, o blob é tentado antes de congelar; o log conta os frames.
- [x] **7. `px_to_mm` calibrado** — feito com a página de Calibração: `[calibration] scale_from` = walls / dots / fixed.
- [x] **8. `y_ref` por coluna** — `[detection] y_ref_mode = "tilted"`: reta ajustada no perfil em repouso (opcional; padrão "flat" = V12).

## Processamento
- [x] **9. Processamento paralelo** — leitura antecipada em thread (1,43×) + vários vídeos em processos (`--jobs`, `[processing] jobs`, campo *Parallel*; `auto` pelos núcleos físicos / núcleos de desempenho do Mac M e pela memória); `slosh bench`; resultados idênticos ao sequencial.
- [x] **10. `merge_summary` para `slosh run --freq`** — a linha de comando junta as linhas como a interface (em ordem de Ω; figuras de resposta a partir dos arquivos); `--replace-summary` recomeça.
- [x] **11. Reprocessar 064_4000 com o decoder `auto`** — 18/18 vídeos; vs MATLAB V12 (`dados_barras_erro_std.dat`): diferença mediana 0,01 barra de erro, máxima 1,03 (`docs/validation/064_4000.md`). Pendente: 0905 e 0930 saem 1 frame deslocados no modo `seek` (resultados iguais).
- [x] **12. Configs para as outras profundidades** — biblioteca de configurações (Ctrl+L: abrir, usar, duplicar para outra profundidade, importar, lixeira; pasta configurável; campo *description*), `slosh import-matlab` e as configs 064_0900/1150/1250/1350/1465 em `configs/` com as calibrações MATLAB.

## Projeto
- [ ] **13. Vídeo de exemplo + CI** — vídeo curto no repositório e testes automáticos no GitHub.

## Home → Processing
- [x] **14. Botão "Process these videos →" na Home** — abre o Processing com a configuração dos vídeos da pasta; sem configuração, oferece criar uma (vídeos e runs preenchidos).
- [x] **15. Janela "onde vão os resultados"** — antes de abrir o Processing: a configuração (lista quando várias usam os vídeos), as pastas de dados e figuras, se vêm do `.toml` ou da interface, quantos runs já têm resultado, botão *Results folder…*.
- [x] **16. "Change…" do Processing renomeado** — *Results folder…*, com dica e opções do menu que dizem o que fazem (só muda onde os resultados são salvos).
- [x] **17. Seleção múltipla na Home** — Ctrl+clique, Shift+clique, Ctrl+A na tabela; a pré-visualização mostra o último arquivo clicado.
- [x] **18. Botão conforme a seleção** — "Process N selected videos →" com vídeos selecionados; "Process all videos of the folder →" sem seleção.
- [x] **19. Fila já marcada no Processing** — os vídeos selecionados, ou todos os da pasta (**incluindo os já processados**, decidido em 26/11/2026). Sem iniciar sozinho: o usuário clica em Start.
- [x] **20. A janela lista o que entra na fila** — vídeos a processar e quantos já têm resultado (serão substituídos).
- [x] **21. Vídeo selecionado na Home que não está na config (ex.: 1020)** — hoje ele some sem aviso. Deve guiar o usuário: ao tentar processá-lo, levar à Configuration com a linha do vídeo já criada (ou à criação guiada do item 31, se não houver config), pedir a janela de tempo (t start / t end) e o que mais faltar, e só então passar ao Processing com ele marcado na fila. Nenhum vídeo selecionado é ignorado em silêncio.
- [x] **22. Vídeos de decaimento (…d) selecionados** — avisar que são processados na aba Damping (ou mandar para lá).

## Damping / Duffing
- [x] **23. Aba Duffing** — ε ± IC95 % (com γ₁), ou "No valid Duffing fit" com o motivo; igual ao `FIT_EPS_ALTURAS.m` com A = 0,64 %; `slosh duffing`.
- [x] **24. Damping só com os vídeos …d** — gráfico δ₁ × Ω sem as corridas forçadas; *Other video…* com aviso, salvo com código …d.
- [ ] **25. `forcing_pct = 0.64` nas configs da série 0,64 %** — com a amplitude medida, o 146,5 mm deixa de ter ajuste válido.

## Sugeridas antes, ainda não decididas
- [ ] **26. Parar / fechar sem erros** — job preso em "Running" após fim anormal do paralelo; checar parada antes de abrir o vídeo nos processos filhos; rótulos do replay parcial; ordem e tempo de espera do closeEvent.
- [ ] **27. Independência do MATLAB** — `scale_from` padrão `"walls"`; tirar o uso automático dos `.mat`.
- [ ] **28. Recalibrar as paredes do 064_4000 com o slosh**.
- [ ] **29. Compilar o manual LaTeX** — não há TeX nesta máquina.

## Usuário sem configuração (testado em 26/11/2026)
Teste: configurações da interface zeradas e uma pasta só com `tank_0900/0950/1000.mp4`.
- Ao abrir, o Processing carrega sozinho a primeira config do repositório (`configs/064_0900.toml`), que não tem nada a ver com os vídeos; o chip "Calibration OK" é dessa outra série. Se os vídeos dela existissem no computador, daria para processar o experimento errado.
- *Process these videos* oferece criar uma config; a Configuration abre com os vídeos e os 3 runs.
- Salvar sem os tempos: um erro de cada vez ("Runs, row 1: 0900: t start is empty").
- Salvar com os tempos funciona com a **profundidade padrão de 400 mm** (nunca perguntada), as ROIs padrão e **sem calibração**. O Processing mostra "Calibration problem", mas o **Start fica ativo**.

- [x] **30. Sem config, nada é carregado sozinho** — o Processing mostra "Nenhuma configuração para estes vídeos" com o botão *Create a configuration*; as configs de exemplo só por escolha explícita.
- [x] **31. Criação guiada da config (passo a passo)** — 1 vídeos (já preenchidos) → 2 tanque e profundidade (obrigatórios, sem padrão silencioso) → 3 ROIs num frame → 4 calibração (paredes, dots, superfície) → 5 janela de tempo de cada run (com ajuda visual: movimento do tanque ao longo do vídeo) → 6 pasta de resultados → 7 salvar e abrir no Processing. Progresso visível; dá para voltar a qualquer passo.
- [x] **32. Start bloqueado com config incompleta** — sem calibração, ROIs ou profundidade: Start desativado, motivo na tela e botão que leva ao passo que falta (*Calibrate now*…).
- [ ] **33. Salvar mostra todos os erros de uma vez** — lista dos campos que faltam, não só o primeiro.

## Manual
- [ ] **34. Manual acessível da Home** — link *Manual* no cartão de boas-vindas e na barra da pasta, e *Help → Manual* (F1). Abre o PDF compilado (precisa do item 29 ou de um PDF incluído no pacote).
- [ ] **35. Ajuda por página** — botão "?" em cada aba que abre a seção correspondente do manual (as seções já têm rótulos: `sec:gui-damping`, `sec:gui-duffing`…).

## Mais sugestões para a Home
- [ ] **36. Progresso do experimento** — faixa com os passos da pasta: Configuração ✓ → Calibração ✓ → Processados 12/18 → Damping → Duffing; cada passo clicável leva à aba.
- [ ] **37. Colunas de estado na tabela** — para cada vídeo: está na config? já tem resultado (data)? Ex.: ✓ / — / "fora da config".
- [ ] **38. Menu do botão direito nas linhas** — Process, Show in Results, Open in file explorer, Copy path.
- [ ] **39. Arrastar e soltar** uma pasta na janela para abri-la.
- [ ] **40. Pastas recentes com resumo** — nº de vídeos, processados x/y, última abertura.
- [ ] **41. Estimativa de tempo** — para os vídeos selecionados, tempo previsto de processamento (a partir do `slosh bench`) e espaço em disco.
- [ ] **42. Nomes fora do padrão** — avisar sobre vídeos que não seguem `<prefixo>_<freq>.mp4` (não entram em nenhuma config). Renomear só com confirmação, porque mexe nos arquivos do usuário.
