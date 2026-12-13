#!/usr/bin/env bash
# Run every check on this repository: a secret scan of the git history, the
# names of tracked files, formatting, lint, the bundles' manifests, the front
# matter of every skill, agent and rule, types, and the tests on Python 3.9
# (macOS system Python) and on the default python3, and the evaluation
# scripts' tests in the tool environment, which has ir_measures and SciPy.
# The tool environment is synced from the lockfile once, up front (failing if
# the lockfile no longer matches pyproject.toml); the checks then run with
# --no-sync, so no check changes it along the way.
# Usage: tools/check.sh   (from anywhere; needs the tools in mise.toml)
set -euo pipefail

cd "$(dirname "$0")/.."
uv sync --locked --quiet
run=(uv run --frozen --no-sync)

# The tools come from PATH; say so when they are not the versions mise.toml pins
# (a Homebrew copy earlier on PATH, for example), since scan results can differ.
pinned() { sed -n "s/^$1 = \"\(.*\)\"$/\1/p" mise.toml; }
for tool in betterleaks pre-commit uv; do
  found="$("$tool" --version 2>&1 | head -1 || true)"
  case "$found" in *"$(pinned "$tool")"*) ;; *) echo "warning: $tool on PATH reports '$found'; mise.toml pins $(pinned "$tool")" ;; esac
done

betterleaks git --redact .
pre-commit validate-config .pre-commit-config.yaml
# File names that must never be committed, checked on every tracked file (CI runs no git hook).
pre-commit run personal-or-secret-files --all-files

"${run[@]}" ruff format --check .
"${run[@]}" ruff check .
python3 -I tools/install.py --list
for bundle in bundles/*/; do
  if [ -d "$bundle" ]; then python3 -I tools/check_frontmatter.py "$bundle"; fi
done

# The tests import the bundles' scripts by module name, so mypy needs their folders too.
script_dirs=()
for scripts in bundles/*/skills/*/scripts; do
  if [ -d "$scripts" ]; then script_dirs+=("$scripts"); fi
done
MYPYPATH="$(IFS=:; echo "${script_dirs[*]-}")" "${run[@]}" mypy tools tests
for scripts in ${script_dirs[@]+"${script_dirs[@]}"}; do
  "${run[@]}" mypy "$scripts"
done

uv run --no-project --python 3.9 python -I -m unittest discover -s tests -t . -q
python3 -I -m unittest discover -s tests -t . -q
# The run comparison needs ir_measures and SciPy, which only the tool environment has:
# the two runs above skip its tests, so they run here.
"${run[@]}" python -I -c 'import ir_measures, scipy'
"${run[@]}" python -I -m unittest discover -s tests -t . -p 'test_evaluation_*.py' -q
echo "all checks passed"
