// Node 内置测试：node demo/tests/engine_core.test.mjs
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const core = require("../src/engine_core.js");

let passed = 0;
function test(name, fn) { fn(); passed++; console.log("PASS", name); }

test("single cylinder stroke boundaries 0/180/360/540/720", () => {
  assert.equal(core.singleCylinderState(0).stroke, "intake");
  assert.equal(core.singleCylinderState(180).stroke, "compression");
  assert.equal(core.singleCylinderState(360).stroke, "power");
  assert.equal(core.singleCylinderState(540).stroke, "exhaust");
  assert.deepEqual(core.singleCylinderState(720), core.singleCylinderState(0));
  assert.equal(core.strokeAt(-180), "exhaust");
});

test("single piston TDC/BDC and valve lifts", () => {
  assert.equal(core.singleCylinderState(0).pistonPosition, 0);
  assert.equal(core.singleCylinderState(180).pistonPosition, 1);
  assert.equal(core.singleCylinderState(360).pistonPosition, 0);
  assert.equal(core.singleCylinderState(540).pistonPosition, 1);
  assert.ok(Math.abs(core.singleCylinderState(90).intakeValveLift - 1) < 1e-4);
  assert.ok(Math.abs(core.singleCylinderState(630).exhaustValveLift - 1) < 1e-4);
  assert.equal(core.singleCylinderState(270).intakeValveLift, 0);
  assert.equal(core.singleCylinderState(90).exhaustValveLift, 0);
});

test("spark at power TDC", () => {
  assert.equal(core.singleCylinderState(360).spark, true);
  assert.equal(core.singleCylinderState(0).spark, false);
  assert.equal(core.singleCylinderState(180).spark, false);
});

test("four-cylinder firing order 1-3-4-2 at 180° intervals", () => {
  const order = [];
  for (let k = 0; k < 4; k++) {
    const theta = (360 + k * 180) % 720;
    const states = core.fourCylinderStates(theta);
    const firing = states.filter(s => s.stroke === "power" && s.spark);
    assert.equal(firing.length, 1, `theta=${theta} should have one firing cylinder`);
    order.push(firing[0].id);
  }
  assert.deepEqual(order, [1, 3, 4, 2]);
  assert.deepEqual(core.SPEC.firingOrder, [1, 3, 4, 2]);
  assert.equal(core.SPEC.firingIntervalDeg, 180);
});

test("four-cylinder piston pairing 1&4 same, 2&3 same/opposite", () => {
  for (const theta of [0, 37, 90, 180, 360, 540, 719]) {
    const [c1, c2, c3, c4] = core.fourCylinderStates(theta);
    assert.ok(Math.abs(c1.pistonPosition - c4.pistonPosition) < 1e-6);
    assert.ok(Math.abs(c2.pistonPosition - c3.pistonPosition) < 1e-6);
    assert.ok(Math.abs(c1.pistonPosition + c2.pistonPosition - 1) < 1e-6);
  }
});

test("each cylinder has all four strokes over 720°", () => {
  for (const id of [1, 2, 3, 4]) {
    const seen = new Set();
    for (let theta = 0; theta < 720; theta += 5) {
      seen.add(core.fourCylinderStates(theta).find(s => s.id === id).stroke);
    }
    assert.deepEqual([...seen].sort(), ["compression", "exhaust", "intake", "power"]);
  }
});

console.log(`ALL ${passed} TESTS PASSED`);
