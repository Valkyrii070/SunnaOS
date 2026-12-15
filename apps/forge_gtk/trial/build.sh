#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.local/node-v24.24.0-linux-x64/bin:$PATH"
test "$(node --version)" = "v24.24.0"
# Keep the development dependency tree out of the copyable trial folder.
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
cp -R src package.json package-lock.json build.mjs "$stage/"
(cd "$stage" && npm ci --ignore-scripts --no-audit --no-fund && npm run build)
mkdir -p dist
cp "$stage"/dist/* dist/
sha256sum -c dist/SHA256SUMS
