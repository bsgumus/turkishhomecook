#!/bin/zsh
# Turkish Home Cook — Tarif Paneli
# Finder'da çift tıklayın: tarayıcıda panel açılır. Kapatmak için bu Terminal penceresini kapatın.
cd "$(dirname "$0")" || exit 1
PY=python3
[ -x "$HOME/anaconda3/bin/python3" ] && PY="$HOME/anaconda3/bin/python3"
"$PY" panel.py
