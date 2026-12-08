#!/usr/bin/env bash
source "$(dirname "$0")/lib.sh"

# Try the mounted cache first. Only the network fallback's diagnostics classify a failed step.
cached_uv() {
    if uv --offline "$@" 2>/dev/null; then
        return 0
    fi
    echo "uv $1: falling back to the network" >&2
    uv "$@"
}

cached_uv sync --frozen
# Exercise the same build backend and fresh hashed install as the offline wheel test.
# Sync alone can fetch locked files without caching the package index metadata.
warm_dir=$(mktemp -d)
trap 'rm -rf "$warm_dir"' EXIT
cached_uv build --package nexloop-eios-core --wheel --out-dir "$warm_dir/wheels" >/dev/null
uv export --offline --frozen --no-dev --no-emit-workspace --format requirements-txt --output-file "$warm_dir/requirements.txt" >/dev/null
uv venv --offline --python .venv/bin/python "$warm_dir/venv" >/dev/null
cached_uv pip install --python "$warm_dir/venv/bin/python" --no-deps --require-hashes -r "$warm_dir/requirements.txt" >/dev/null
