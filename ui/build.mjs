// Builds the page into the Python package, so that nobody needs Node to use hail.
import { build } from "esbuild";
import { cp } from "node:fs/promises";

const out = "../src/hail/page/web";
await build({
  entryPoints: { app: "src/main.tsx", style: "src/style.css" },
  outdir: out,
  bundle: true,
  minify: true,
  format: "esm",
  target: "es2022",
  jsx: "automatic",
  jsxImportSource: "preact",
  external: ["*.woff2"],
  legalComments: "none",
  logLevel: "warning",
});
const FONTS = {
  "garamond": ["eb-garamond", "eb-garamond-latin-600-normal"],
  "jost": ["jost", "jost-latin-400-normal"],
  "jost-medium": ["jost", "jost-latin-500-normal"],
  "plex-mono": ["ibm-plex-mono", "ibm-plex-mono-latin-400-normal"],
};
for (const [name, [pack, file]] of Object.entries(FONTS)) {
  await cp(`node_modules/@fontsource/${pack}/files/${file}.woff2`, `${out}/${name}.woff2`);
  await cp(`node_modules/@fontsource/${pack}/LICENSE`, `${out}/${pack}-LICENSE.txt`);
}
for (const name of ["index.html", "icon.svg"]) await cp(`src/${name}`, `${out}/${name}`);
