#!/bin/bash
set -euo pipefail
iris_dir="$HOME/.local/share/iris"
command -v python3 >/dev/null
command -v git >/dev/null
if [ ! -d "$iris_dir" ]; then
  mkdir -p "$(dirname "$iris_dir")"
  git clone https://github.com/n-bross/iris.git "$iris_dir"
fi
cd "$iris_dir"
git pull --ff-only
python3 iris.py import
python3 iris.py publish
python3 iris.py auto
