import {build} from "esbuild"
import {execFileSync} from "node:child_process"
import {createHash} from "node:crypto"
import {readFileSync, writeFileSync, existsSync} from "node:fs"

const read = path => readFileSync(path, "utf8")
// The strict scheme CSP forbids inline <style>. Export the pinned view's base
// rules at build time instead. Fail closed if an upgrade changes this hook.
const staticStyles = {
  name: "external-codemirror-css",
  setup(build) {
    build.onLoad({filter: /\/@codemirror\/view\/dist\/index\.js$/}, ({path}) => {
      const source = read(path)
      const mount = "StyleModule.mount(this.root, this.styleModules.concat(baseTheme$1).reverse(), nonce ? { nonce } : undefined);"
      if (source.split(mount).length !== 2) throw Error("Review the CodeMirror CSS export for this version")
      return {contents: source.replace(mount, "") + "\nexport {baseTheme$1 as forgeBase};"}
    })
  }
}

const js = "dist/forge-editor.js", css = "dist/forge-editor.css"
const result = await build({entryPoints: ["src/editor.js"], bundle: true, outfile: js, metafile: true,
                            minify: true, target: "safari16", plugins: [staticStyles]})
const base = execFileSync(process.execPath, [js], {encoding: "utf8"})
writeFileSync(css, base + read("src/editor.css"))
const lock = JSON.parse(read("package-lock.json"))
const licenses = new Map()
const names = new Set()
for (const input in result.metafile.inputs) {
  const parts = input.match(/^node_modules\/((?:@[^/]+\/)?[^/]+)\//)
  if (!parts) continue
  const dir = "node_modules/" + parts[1]
  const pkg = lock.packages[dir]
  if (!existsSync(dir + "/LICENSE") || pkg.license !== "MIT") throw Error("Review licence of " + dir)
  const license = read(dir + "/LICENSE").trim()
  const name = parts[1] + " " + pkg.version
  names.add(name)
  if (!licenses.has(license)) licenses.set(license, new Set())
  licenses.get(license).add(name)
}
const hashes = [js, css].map(path => createHash("sha256").update(readFileSync(path)).digest("hex") + "  " + path)
const sections = ["# Forge editor bundle", "Built with Node " + process.version + " and esbuild " + lock.packages["node_modules/esbuild"].version,
  "Run ./build.sh from a Linux developer checkout. Verify with sha256sum -c dist/SHA256SUMS. To update, pin exact versions, regenerate package-lock.json, review the CSS hook and licences, rebuild twice and rerun T10.",
  "## SHA-256", hashes.map(line => "    " + line).join("\n"), "## Bundled packages", [...names].sort().map(n => "- " + n).join("\n")]
for (const [license, packages] of licenses) sections.push("## " + [...packages].sort().join(", "), license)
writeFileSync("dist/SHA256SUMS", hashes.join("\n") + "\n")
writeFileSync("dist/README.md", sections.join("\n\n") + "\n")
