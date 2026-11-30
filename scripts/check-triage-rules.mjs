// Run offline boundary fixtures against the actual TypeScript implementation.
import assert from "node:assert/strict";
import fs from "node:fs";
import ts from "typescript";

const source = fs.readFileSync(new URL("../src/lib/triage.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } });
const api = {};
new Function("exports", outputText)(api);
const cases = JSON.parse(fs.readFileSync(new URL("../backend/tests/triage_guard_cases.json", import.meta.url), "utf8"));
const levels = ["LOW", "MEDIUM", "HIGH", "CRITICAL"];
const names = { heart_rate: "hr", respiratory_rate: "rr", temperature: "temp", systolic: "sys", diastolic: "dia" };
for (const test of cases) {
  const input = Object.fromEntries(Object.entries(test.input).map(([key, value]) => [names[key] ?? key, value]));
  const result = api.assessRisk({ symptoms: [], conditions: [], ...input });
  const codes = result.factors.map(f => f.code).filter(Boolean);
  if (test.code) {
    assert(codes.includes(test.code), JSON.stringify(test));
    assert(levels.indexOf(result.level) >= levels.indexOf(test.minimum), JSON.stringify(test));
  }
  if (test.absent) assert(!codes.includes(test.absent), JSON.stringify(test));
  if (test.absent_prefix) assert(!codes.some(c => c.startsWith(test.absent_prefix)), JSON.stringify(test));
}
assert.equal(api.assessRisk({ age: 30, symptoms: [], conditions: [], dia: 35 }).level, "HIGH");
assert.equal(api.assessRisk({ age: 30, symptoms: [], conditions: [], rr: 9 }).level, "HIGH");
console.log(`${cases.length} shared boundary cases and 2 offline escalation regressions passed.`);
