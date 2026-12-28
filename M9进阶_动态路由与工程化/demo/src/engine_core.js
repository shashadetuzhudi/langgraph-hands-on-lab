/* 教学级四冲程发动机运动学核心（纯函数，可在浏览器 file:// 与 Node 中运行）。
 * 循环角 phase ∈ [0,720)：0-180 进气，180-360 压缩，360-540 做功，540-720 排气。
 * 单缸与直列四缸共用同一规则；四缸点火顺序 1-3-4-2，点间隔 180°。
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.EngineCore = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  const FIRING_ORDER = [1, 3, 4, 2];
  // phase_i = (theta + offset_i) mod 720；当 phase_i=360° 时该缸点火/开始做功。
  // 由此 theta=360→缸1、540→缸3、720/0→缸4、180→缸2，按 1-3-4-2 循环。
  const PHASE_OFFSETS = { 1: 0, 2: 180, 3: 540, 4: 360 };
  const STROKE_LABELS = { intake: "进气", compression: "压缩", power: "做功", exhaust: "排气" };

  function normTheta(theta) {
    let t = Number(theta);
    if (!Number.isFinite(t)) throw new Error("theta must be a finite number");
    t = ((t % 720) + 720) % 720;
    return t;
  }

  function strokeAt(phase) {
    phase = ((Number(phase) % 720) + 720) % 720;
    if (phase < 180) return "intake";
    if (phase < 360) return "compression";
    if (phase < 540) return "power";
    return "exhaust";
  }

  // 教学简化气门升程：正弦 0..1（进气 0-180°，排气 540-720°）；边界闭合。
  function intakeLift(phase) {
    phase = ((Number(phase) % 720) + 720) % 720;
    return phase < 180 ? Math.sin(Math.PI * phase / 180) : 0;
  }
  function exhaustLift(phase) {
    phase = ((Number(phase) % 720) + 720) % 720;
    return phase >= 540 ? Math.sin(Math.PI * (phase - 540) / 180) : 0;
  }

  // 物理曲轴角 = phase mod 360；0° 上止点、180° 下止点。
  function crankAngle(phase) { return ((Number(phase) % 360) + 360) % 360; }
  // 0=上止点(TDC)，1=下止点(BDC)，光滑简谐运动（教学示意，活塞位移归一化）。
  function pistonPosition(phase) { return (1 - Math.cos(crankAngle(phase) * Math.PI / 180)) / 2; }

  function makeCylinderState(id, theta, offset) {
    const phase = (((normTheta(theta) + offset) % 720) + 720) % 720;
    const crank = crankAngle(phase);
    return {
      id: id,
      phaseDeg: Number(phase.toFixed(3)),
      crankAngleDeg: Number(crank.toFixed(3)),
      stroke: strokeAt(phase),
      strokeLabel: STROKE_LABELS[strokeAt(phase)],
      intakeValveLift: Number(intakeLift(phase).toFixed(5)),
      exhaustValveLift: Number(exhaustLift(phase).toFixed(5)),
      pistonPosition: Number(pistonPosition(phase).toFixed(5)),
      spark: Math.abs(phase - 360) <= 5, // 做功上止点附近点火（±5°教学窗口）
    };
  }

  function singleCylinderState(theta) { return makeCylinderState(1, theta, 0); }
  function fourCylinderStates(theta) {
    return [1, 2, 3, 4].map((id) => makeCylinderState(id, theta, PHASE_OFFSETS[id]));
  }

  const SPEC = {
    engineType: "四冲程汽油机（教学运动学模型）",
    cycleDeg: 720,
    strokes: [
      { name: "intake", label: "进气", startDeg: 0, endDeg: 180 },
      { name: "compression", label: "压缩", startDeg: 180, endDeg: 360 },
      { name: "power", label: "做功", startDeg: 360, endDeg: 540 },
      { name: "exhaust", label: "排气", startDeg: 540, endDeg: 720 },
    ],
    firingOrder: FIRING_ORDER.slice(),
    phaseOffsets: { ...PHASE_OFFSETS },
    firingIntervalDeg: 180,
    note: "运动学教学模型：曲轴/活塞/气门/点火相位；不含燃烧CFD/热力学/真实硬件。",
  };

  return { FIRING_ORDER, PHASE_OFFSETS, STROKE_LABELS, SPEC, normTheta, strokeAt, intakeLift, exhaustLift, crankAngle, pistonPosition, singleCylinderState, fourCylinderStates };
});
