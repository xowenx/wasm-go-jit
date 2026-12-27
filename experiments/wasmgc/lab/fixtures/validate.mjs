import { readFileSync } from "node:fs";
import { basename } from "node:path";
for (const file of process.argv.slice(2)) {
  const bytes = readFileSync(file);
  let error = "";
  try { new WebAssembly.Module(bytes); } catch (e) { error = String(e); }
  console.log(JSON.stringify({ file: basename(file), ok: WebAssembly.validate(bytes), error }));
}
