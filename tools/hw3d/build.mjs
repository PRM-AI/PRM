import * as esbuild from "esbuild";
import path from "node:path";
const [entry, outfile] = process.argv.slice(2);
const three = path.resolve("node_modules/three/build/three.webgpu.js");
await esbuild.build({ entryPoints: [entry], outfile, bundle: true, minify: true, format: "iife", logLevel: "warning",
  plugins: [{ name: "three-webgpu", setup(b) { b.onResolve({ filter: /^three$/ }, () => ({ path: three })); } }] });
