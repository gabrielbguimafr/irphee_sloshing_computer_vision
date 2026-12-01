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
