#!/bin/zsh

ROOT="${0:A:h}"
cd "$ROOT" || exit 1

if [[ -x ".venv/bin/qwen-caption-gui" ]]; then
  exec ".venv/bin/qwen-caption-gui"
fi

exec uv run qwen-caption-gui
