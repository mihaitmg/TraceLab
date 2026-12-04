// Generate TypeScript wire types from the backend JSON Schema (`make contracts`).
// Usage: node scripts/generate-contracts.mjs <schema.json> <output.ts>
import { readFile, writeFile } from "node:fs/promises";
import { compile } from "json-schema-to-typescript";

const [schemaPath, outPath] = process.argv.slice(2);
if (!schemaPath || !outPath) {
  console.error("usage: generate-contracts.mjs <schema.json> <output.ts>");
  process.exit(2);
}

const schema = JSON.parse(await readFile(schemaPath, "utf8"));

// Pydantic gives every field a `title`, which json-schema-to-typescript turns into one
// exported alias per field (`Line`, `Array`, `Function`...). Keep titles only on the
// model definitions so the output names models, and inlines field types.
function stripFieldTitles(node, isModel) {
  if (Array.isArray(node)) {
    node.forEach((item) => stripFieldTitles(item, false));
    return;
  }
  if (node === null || typeof node !== "object") return;
  if (!isModel) delete node.title;
  for (const [key, value] of Object.entries(node)) {
    if (key === "$defs") {
      Object.values(value).forEach((def) => stripFieldTitles(def, true));
    } else if (key === "properties") {
      Object.values(value).forEach((prop) => stripFieldTitles(prop, false));
    } else {
      stripFieldTitles(value, false);
    }
  }
}
stripFieldTitles(schema, true);
const banner = [
  "/* eslint-disable */",
  "/**",
  " * Generated from the backend Pydantic wire contracts. Do not edit by hand:",
  " * run `make contracts` after changing backend/src/tracelab/contracts/.",
  " */",
].join("\n");

const ts = await compile(schema, "TraceLabContracts", {
  bannerComment: banner,
  additionalProperties: false,
  strictIndexSignatures: true,
  enableConstEnums: false,
  unknownAny: true,
  format: true,
  style: { semi: true, singleQuote: false, printWidth: 100, trailingComma: "all" },
});

await writeFile(outPath, ts, "utf8");
console.log(`wrote ${outPath}`);
