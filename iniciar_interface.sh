#!/usr/bin/env bash
# ======================================================================
#  slosh - INICIA A INTERFACE GRÁFICA (Linux / macOS)
#
#  Uso:  ./iniciar_interface.sh            (ou: bash iniciar_interface.sh)
#        ./iniciar_interface.sh <pasta>     abre direto na pasta de um ensaio
#
#  Na primeira vez ele prepara o ambiente sozinho (cria a pasta .venv e
#  instala o programa com a interface). Isso leva alguns minutos e
#  precisa de internet. Nas vezes seguintes a janela abre direto.
#
#  Requisito: Python 3.10 ou mais novo.
# ======================================================================
set -e
cd "$(dirname "$0")"

VENV_PY=".venv/bin/python"

if [ ! -x "$VENV_PY" ]; then
    echo "=============================================================="
    echo " slosh - primeira execução: preparando o ambiente"
    echo " Isso só acontece uma vez e pode levar alguns minutos."
    echo "=============================================================="
    PY=""
    for cand in python3 python; do
        if command -v "$cand" >/dev/null 2>&1 &&
           "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
            PY="$cand"; break
        fi
    done
    if [ -z "$PY" ]; then
        echo "Não encontrei o Python 3.10 ou mais novo. Instale-o e rode este arquivo de novo."
        exit 1
    fi
    echo "[1/2] Criando o ambiente Python em .venv ..."
    "$PY" -m venv .venv
fi

if ! "$VENV_PY" -c "import slosh.gui.app, PySide6, cv2, scipy, matplotlib" >/dev/null 2>&1; then
    echo "[2/2] Instalando o slosh e as dependências da interface ..."
    "$VENV_PY" -m pip install --upgrade pip --quiet
    "$VENV_PY" -m pip install -e ".[gui]"
fi

exec "$VENV_PY" -m slosh.gui "$@"
