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
- [ ] **11. Reprocessar 064_4000 com o decoder `auto`**.
- [ ] **12. Configs para as outras profundidades**.

## Projeto
- [ ] **13. Vídeo de exemplo + CI** — vídeo curto no repositório e testes automáticos no GitHub.
