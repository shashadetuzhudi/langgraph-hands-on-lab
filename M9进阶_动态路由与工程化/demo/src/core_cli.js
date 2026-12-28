// 供 Python 模块工具调用成品核心（Node 子进程）：只输出 JSON 结果。
const core = require("./engine_core.js");
const action = process.argv[2] || "spec";
const arg = process.argv[3];
try {
  let out;
  if (action === "spec") out = { ok: true, data: core.SPEC };
  else if (action === "single") out = { ok: true, data: core.singleCylinderState(Number(arg)) };
  else if (action === "four") out = { ok: true, data: { firingOrder: core.FIRING_ORDER, cylinders: core.fourCylinderStates(Number(arg)) } };
  else throw new Error("unknown action: " + action);
  process.stdout.write(JSON.stringify(out));
} catch (err) {
  process.stdout.write(JSON.stringify({ ok: false, error: String(err && err.message || err) }));
  process.exitCode = 1;
}
