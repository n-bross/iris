#!/bin/bash
set -euo pipefail
iris_dir="$HOME/.local/share/iris"
iris_repo='https://github.com/n-bross/iris.git'
for tool in python3 git; do
  command -v "$tool" >/dev/null || { echo "Iris setup: $tool is required but not installed." >&2; exit 1; }
done
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' ||
  { echo "Iris setup: Python 3.9+ is required, found $(python3 --version 2>&1)." >&2; exit 1; }
if [ ! -d "$iris_dir" ]; then
  mkdir -p "$(dirname "$iris_dir")"
  git clone "$iris_repo" "$iris_dir"
fi
cd "$iris_dir"
# Only run and publish from the real Iris checkout, never another repository.
is_iris() { [[ "$1" =~ ^(https://github\.com/|git@github\.com:|ssh://git@github\.com/)n-bross/iris(\.git)?/?$ ]]; }
toplevel="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [ "$(cd "$toplevel" 2>/dev/null && pwd -P)" != "$(pwd -P)" ] ||
   ! is_iris "$(git remote get-url origin 2>/dev/null)" ||
   ! is_iris "$(git remote get-url --push origin 2>/dev/null)" ||
   [[ "$(git rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null)" != origin/* ]]; then
  echo "Iris setup: $iris_dir exists but is not an Iris checkout tracking $iris_repo." >&2
  exit 1
fi
# Pull, import, publish and timer setup run under one Iris lock.
python3 iris.py setup
