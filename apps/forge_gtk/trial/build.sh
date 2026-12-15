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
# Check the actual parser before replacing a working bundle. The bench
# repeats this comparison inside WebKit, without Node or a Qt environment.
node --input-type=module - "$stage" <<'JS' > "$stage/spans.json"
import {readFileSync} from "node:fs"
import {pathToFileURL} from "node:url"
const {spans} = await import(pathToFileURL(process.argv[2] + "/src/gdscript.js"))
console.log(JSON.stringify(spans(readFileSync("player.gd", "utf8"))))
JS
python3 colour_check.py < "$stage/spans.json"
mkdir -p dist
cp "$stage"/dist/* dist/
sha256sum -c dist/SHA256SUMS
