// Offline bridge for morluto/rea. See ../third_party/rea/LICENSE.
// Models and input files never supply a module path or executable code.
import {readFileSync} from "node:fs";
import {stripTypeScriptTypes} from "node:module";
import {posix} from "node:path";
import vm from "node:vm";

const sources = [
  "domain/gamecubeDol.ts", "domain/binaryContainer.ts", "domain/hexLiteral.ts",
  "domain/parseFailure.ts", "domain/result.ts", "domain/virtualFileMapping.ts",
  "kernel/isSafeByteRange.ts", "kernel/partitionPoint.ts", "kernel/reportedSystemCode.ts"
];
const context = vm.createContext({Buffer}, {codeGeneration: {strings: false, wasm: false}});
const modules = new Map();
for (const name of sources) {
  const file = new URL("../third_party/rea/src/" + name, import.meta.url);
  const code = stripTypeScriptTypes(readFileSync(file, "utf8"), {mode: "transform"});
  modules.set(name, new vm.SourceTextModule(code, {identifier: name, context}));
}
const link = (request, ref) => {
  const key = posix.join(posix.dirname(ref.identifier), request.replace(/\.js$/, ".ts"));
  if (!modules.has(key)) throw new Error("Unexpected REA dependency");
  return modules.get(key);
};
async function load(key) {
  const mod = modules.get(key);
  if (mod.status === "unlinked") await mod.link(link);
  if (mod.status === "linked") await mod.evaluate({timeout: 3000});
  return mod.namespace;
}
const {parseDolHeader} = await load("domain/gamecubeDol.ts");
const {resolveMappedFileOffset} = await load("domain/virtualFileMapping.ts");
const {files, address} = JSON.parse(readFileSync(0, "utf8"));
const results = files.map(({header, size}) => {
  const parsed = parseDolHeader(Buffer.from(header, "hex"), size);
  if (!parsed.ok) return parsed;
  const {sections, bssGaps, entryPoint} = parsed.value;
  const ranges = sections.map(s => ({address: BigInt(s.address), offset: s.fileOffset, size: s.size}));
  const zeros = bssGaps.map(s => ({address: BigInt(s.address), size: BigInt(s.size)}));
  const lookup = address ?? entryPoint;
  const mapped = resolveMappedFileOffset(ranges, BigInt(lookup), 1, zeros);
  return {...parsed, mapping: mapped.ok ? {offset: mapped.value} : {reason: mapped.error.reason}};
});
process.stdout.write(JSON.stringify(results));
