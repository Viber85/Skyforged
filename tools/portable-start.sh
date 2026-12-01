#!/usr/bin/env bash
set -euo pipefail
payload="${SKYFORGED_PAYLOAD:?Launch using AppImage}"
base="${XDG_DATA_HOME:-$HOME/.local/share}/skyforged-dev"
mkdir -p "$base/toolchains"
exec 9>"$base/toolchain.lock"
flock 9
key="$(cat "$payload/toolchain-id.txt")"
[[ "$key" =~ ^[a-f0-9]{64}$ ]] || exit 1
prefix="$base/toolchains/$key"
if [[ ! -f "$prefix/.ready" ]]; then
    # Never move a relocated conda environment after conda-unpack.
    [[ ! -e "$prefix" ]] || { echo "Incomplete toolchain at $prefix; remove only that directory and retry" >&2; exit 1; }
    mkdir -p "$prefix"
    trap 'rm -rf -- "$prefix"' ERR
    tar -xzf "$payload/toolchain.tar.gz" -C "$prefix"
    "$prefix/bin/python" "$prefix/bin/conda-unpack"
    touch "$prefix/.ready"
    trap - ERR
fi
flock -u 9
export PATH="$prefix/bin:$PATH"
export CONDA_PREFIX="$prefix"
export CMAKE_PREFIX_PATH="$prefix"
export PKG_CONFIG_PATH="$prefix/lib/pkgconfig:$prefix/share/pkgconfig"
export CPATH="$prefix/include"
export LIBRARY_PATH="$prefix/lib"
export QT_PLUGIN_PATH="$prefix/lib/qt6/plugins"
export SSL_CERT_FILE="$prefix/ssl/cacert.pem"
export GIT_SSL_CAINFO="$SSL_CERT_FILE"
# Do not export LD_LIBRARY_PATH globally: host Mesa/Vulkan drivers must keep their host ABI.
exec "$prefix/bin/python" "$payload/portable_workspace.py" "$payload/project" "$@"
