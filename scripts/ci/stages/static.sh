#!/usr/bin/env bash
source "$(dirname "$0")/lib.sh"
uv run --frozen python scripts/check_publication.py
uv run --frozen python scripts/check_pi_source.py
uv run --frozen python scripts/check_definer_search_path.py
uv run --frozen python scripts/generate_contracts.py --check
uv run --frozen python docs/handoff/tools/validate_handoff.py --planning planning
# K1: ARCHITECTURE §4.2 indexes every nexloop_eios module; new design docs keep a rejected-approaches section.
uv run --frozen python scripts/check_docs.py
# NX-036: hosted workflows never run unreviewed code with secrets or write access (AT-054 static half); public files present.
uv run --frozen python scripts/check_ci_isolation.py
uv run --frozen python scripts/check_public_files.py
# Python static checks: ruff basic rules on every file; pyflakes, ruff format and ty on scripts/ci/python-strict-files.txt.
uv run --frozen python scripts/check_python_static.py
