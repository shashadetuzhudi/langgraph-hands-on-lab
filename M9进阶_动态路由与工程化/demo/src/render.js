/* Canvas 剖视渲染：单缸 / 直列四缸（依赖 EngineCore 全局纯函数） */
(function () {
  const COLORS = { intake: "#38bdf8", compression: "#f59e0b", power: "#ef4444", exhaust: "#a78bfa" };
  const LABELS = { intake: "进气", compression: "压缩", power: "做功", exhaust: "排气" };
  const W = 1120, H = 650;

  function rr(ctx, x, y, w, h, r) {
    r = Math.min(r, w / 2, h / 2);
    ctx.beginPath(); ctx.moveTo(x + r, y); ctx.lineTo(x + w - r, y); ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r); ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h); ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r); ctx.lineTo(x, y + r); ctx.quadraticCurveTo(x, y, x + r, y); ctx.closePath();
  }
  function txt(ctx, s, x, y, opts = {}) {
    ctx.save(); ctx.font = (opts.bold ? "600 " : "") + (opts.size || 14) + "px 'Microsoft YaHei', sans-serif";
    ctx.fillStyle = opts.color || "#cfe1f5"; ctx.textAlign = opts.align || "left"; ctx.textBaseline = opts.baseline || "middle";
    ctx.fillText(s, x, y); ctx.restore();
  }
  function line(ctx, x1, y1, x2, y2, color, width = 1, dash = []) {
    ctx.save(); ctx.strokeStyle = color || "#2b4668"; ctx.lineWidth = width; ctx.setLineDash(dash);
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke(); ctx.restore();
  }

  function drawTimeline(ctx, theta, mode) {
    const x0 = 90, x1 = W - 90, y = 78, h = 20, seg = (x1 - x0) / 4;
    const strokes = ["intake", "compression", "power", "exhaust"];
    strokes.forEach((s, i) => {
      ctx.fillStyle = COLORS[s]; rr(ctx, x0 + i * seg, y, seg - 2, h, 5); ctx.globalAlpha = 0.85; ctx.fill(); ctx.globalAlpha = 1;
      txt(ctx, LABELS[s] + " " + (i * 180) + "°", x0 + i * seg + seg / 2, y + h + 14, { align: "center", size: 12, color: COLORS[s] });
    });
    const mx = x0 + (theta / 720) * (x1 - x0);
    line(ctx, mx, y - 9, mx, y + h + 6, "#ffffff", 2);
    ctx.fillStyle = "#ffffff"; ctx.beginPath(); ctx.arc(mx, y - 9, 4, 0, Math.PI * 2); ctx.fill();
    txt(ctx, mode === "single" ? "单缸 · 一个四冲程循环 720°" : "直列四缸 · 循环 720° · 点火顺序 1 → 3 → 4 → 2（间隔 180°）", 90, 42, { size: 16, bold: true, color: "#e5eefb" });
    txt(ctx, "曲轴角 θ = " + theta.toFixed(0) + "°", W - 90, 42, { size: 15, align: "right", color: "#93c5fd", bold: true });
  }

  function drawValve(ctx, x, topY, lift, color, label) {
    const y = topY - 36 + lift * 22;
    line(ctx, x, y - 18, x, topY + 14, color, 4);
    ctx.fillStyle = color; rr(ctx, x - 10, topY + 8, 20, 7, 3); ctx.fill();
    txt(ctx, label, x + (label === "进气" ? -22 : 22), y - 22, { size: 12, align: "center", color: color, bold: true });
  }

  function drawSingle(ctx, state, theta) {
    const s = window.EngineCore.singleCylinderState(theta), col = COLORS[s.stroke];
    const cx = 410, topY = 150, bore = 160, cylH = 260, pistonH = 44, travel = 178;
    const left = cx - bore / 2, right = cx + bore / 2;
    // engine block
    ctx.fillStyle = "#12253c"; rr(ctx, left - 46, topY - 42, bore + 92, cylH + 170, 18); ctx.fill();
    ctx.strokeStyle = "#2b4668"; ctx.lineWidth = 2; ctx.stroke();
    // chamber
    const chamberTop = topY - 10, pistonTop = topY + 26 + s.pistonPosition * travel;
    const grad = ctx.createLinearGradient(0, chamberTop, 0, pistonTop);
    grad.addColorStop(0, col); grad.addColorStop(1, "#0b1a2c");
    ctx.fillStyle = grad; ctx.globalAlpha = s.stroke === "compression" ? 0.25 + s.pistonPosition * 0.15 : 0.24; ctx.fillRect(left + 4, chamberTop, bore - 8, pistonTop - chamberTop); ctx.globalAlpha = 1;
    // cylinder walls
    ctx.strokeStyle = "#6b8fb5"; ctx.lineWidth = 3;
    line(ctx, left, topY, left, topY + cylH, "#6b8fb5", 4); line(ctx, right, topY, right, topY + cylH, "#6b8fb5", 4);
    // head/valves/spark
    drawValve(ctx, cx - 48, topY, s.intakeValveLift, COLORS.intake, "进气");
    drawValve(ctx, cx + 48, topY, s.exhaustValveLift, COLORS.exhaust, "排气");
    // spark plug
    line(ctx, cx, topY - 40, cx, topY + 12, "#e2e8f0", 5);
    ctx.fillStyle = "#e2e8f0"; ctx.fillRect(cx - 7, topY - 54, 14, 15);
    if (s.spark) {
      ctx.save(); ctx.strokeStyle = "#fde047"; ctx.lineWidth = 2; ctx.shadowColor = "#fde047"; ctx.shadowBlur = 14;
      for (let i = -2; i <= 2; i++) { line(ctx, cx, topY + 14, cx + i * 7, topY + 28 + Math.abs(i) * 2, "#fde047", 2); }
      ctx.restore(); txt(ctx, "点火", cx + 16, topY + 16, { color: "#fde047", size: 12, bold: true });
    }
    // piston
    ctx.fillStyle = "#cbd5e1"; rr(ctx, left + 6, pistonTop, bore - 12, pistonH, 8); ctx.fill();
    ctx.fillStyle = "#64748b"; ctx.fillRect(left + 14, pistonTop + 8, bore - 28, 4); ctx.fillRect(left + 14, pistonTop + 17, bore - 28, 4);
    txt(ctx, "活塞", cx, pistonTop + pistonH / 2, { align: "center", color: "#0f172a", size: 13, bold: true });
    // crank
    const crankY = topY + cylH + 74, cr = 58, ang = s.crankAngleDeg * Math.PI / 180;
    const pinX = cx + cr * Math.sin(ang), pinY = crankY - cr * Math.cos(ang);
    line(ctx, cx, pistonTop + pistonH * 0.55, pinX, pinY, "#fbbf24", 10);
    ctx.fillStyle = "#334155"; ctx.beginPath(); ctx.arc(cx, crankY, 34, 0, Math.PI * 2); ctx.fill(); ctx.strokeStyle = "#94a3b8"; ctx.lineWidth = 3; ctx.stroke();
    ctx.fillStyle = "#fbbf24"; ctx.beginPath(); ctx.arc(pinX, pinY, 10, 0, Math.PI * 2); ctx.fill();
    txt(ctx, "曲轴", cx + 42, crankY + 28, { size: 12, color: "#94a3b8" });
    txt(ctx, "连杆", cx + 34, (pistonTop + pinY) / 2 - 8, { size: 12, color: "#fbbf24" });
    // labels
    txt(ctx, "火花塞", cx + 16, topY - 48, { size: 12, color: "#e2e8f0" });
    txt(ctx, "气缸", left - 8, topY + 90, { size: 12, color: "#94a3b8", align: "right" });
    // right panel
    const px = 710, py = 140, pw = 350, ph = 430;
    ctx.fillStyle = "rgba(8,20,38,.88)"; rr(ctx, px, py, pw, ph, 14); ctx.fill(); ctx.strokeStyle = "#2b4668"; ctx.stroke();
    txt(ctx, "单缸状态", px + 22, py + 30, { size: 17, bold: true, color: "#e5eefb" });
    ctx.fillStyle = col; rr(ctx, px + 22, py + 52, pw - 44, 55, 10); ctx.fill();
    txt(ctx, s.strokeLabel + " 冲程", px + pw / 2, py + 80, { size: 26, bold: true, color: "#081426", align: "center" });
    const rows = [
      ["循环相位", s.phaseDeg.toFixed(1) + "°"], ["曲轴转角", s.crankAngleDeg.toFixed(1) + "°"],
      ["活塞位置", (s.pistonPosition * 100).toFixed(0) + "%（0上止点 / 100%下止点）"],
      ["进气门开度", (s.intakeValveLift * 100).toFixed(0) + "%"], ["排气门开度", (s.exhaustValveLift * 100).toFixed(0) + "%"],
      ["火花点火", s.spark ? "是（做功上止点附近）" : "否"],
    ];
    rows.forEach((r, i) => { txt(ctx, r[0], px + 24, py + 140 + i * 31, { size: 13, color: "#8fa5c0" }); txt(ctx, r[1], px + pw - 24, py + 140 + i * 31, { size: 13, align: "right", color: "#e5eefb", bold: true }); });
    txt(ctx, "四冲程顺序", px + 24, py + 340, { size: 13, color: "#8fa5c0" });
    ["intake", "compression", "power", "exhaust"].forEach((k, i) => {
      const x = px + 24 + i * 78; ctx.fillStyle = COLORS[k]; ctx.globalAlpha = s.stroke === k ? 1 : 0.28; rr(ctx, x, py + 354, 68, 30, 7); ctx.fill(); ctx.globalAlpha = 1;
      txt(ctx, LABELS[k], x + 34, py + 369, { align: "center", size: 13, color: "#061220", bold: s.stroke === k });
    });
    txt(ctx, "教学模型：气门升程为光滑简化曲线；点火窗口为做功上止点 ±5°", px + 24, py + 408, { size: 11, color: "#8fa5c0" });
  }

  function drawFour(ctx, states, theta) {
    const topY = 132, bore = 100, cylH = 230, pistonH = 32, travel = 142, crankY = 466, cr = 42;
    const centers = [220, 420, 620, 820];
    ctx.fillStyle = "#101f34"; rr(ctx, 80, topY - 46, 960, 438, 20); ctx.fill(); ctx.strokeStyle = "#2b4668"; ctx.lineWidth = 2; ctx.stroke();
    // shared crankshaft line
    line(ctx, centers[0] - 52, crankY, centers[3] + 52, crankY, "#94a3b8", 10);
    states.forEach((s, i) => {
      const cx = centers[i], col = COLORS[s.stroke], left = cx - bore / 2, right = cx + bore / 2;
      const pistonTop = topY + 18 + s.pistonPosition * travel;
      // cylinder walls & chamber
      const grad = ctx.createLinearGradient(0, topY - 6, 0, pistonTop); grad.addColorStop(0, col); grad.addColorStop(1, "#0b1a2c");
      ctx.fillStyle = grad; ctx.globalAlpha = 0.24; ctx.fillRect(left + 3, topY - 6, bore - 6, pistonTop - topY + 6); ctx.globalAlpha = 1;
      line(ctx, left, topY - 4, left, topY + cylH, "#6b8fb5", 4); line(ctx, right, topY - 4, right, topY + cylH, "#6b8fb5", 4);
      // valves simplified
      drawValve(ctx, cx - 28, topY, s.intakeValveLift, COLORS.intake, "进");
      drawValve(ctx, cx + 28, topY, s.exhaustValveLift, COLORS.exhaust, "排");
      // spark
      line(ctx, cx, topY - 34, cx, topY + 8, "#e2e8f0", 4);
      if (s.spark) {
        ctx.save(); ctx.strokeStyle = "#fde047"; ctx.lineWidth = 2; ctx.shadowColor = "#fde047"; ctx.shadowBlur = 12;
        for (let k = -1; k <= 1; k++) line(ctx, cx, topY + 10, cx + k * 7, topY + 20, "#fde047", 2); ctx.restore();
      }
      // piston
      ctx.fillStyle = i === states.findIndex(x => x.spark) ? "#f8fafc" : "#cbd5e1"; rr(ctx, left + 5, pistonTop, bore - 10, pistonH, 6); ctx.fill();
      ctx.fillStyle = "#64748b"; ctx.fillRect(left + 10, pistonTop + 7, bore - 20, 3);
      // crank/rod
      const ang = s.crankAngleDeg * Math.PI / 180, pinX = cx + cr * Math.sin(ang), pinY = crankY - cr * Math.cos(ang);
      line(ctx, cx, pistonTop + pistonH * 0.55, pinX, pinY, "#fbbf24", 7);
      ctx.fillStyle = "#334155"; ctx.beginPath(); ctx.arc(cx, crankY, 25, 0, Math.PI * 2); ctx.fill(); ctx.strokeStyle = "#94a3b8"; ctx.lineWidth = 2; ctx.stroke();
      ctx.fillStyle = s.spark ? "#fde047" : "#fbbf24"; ctx.beginPath(); ctx.arc(pinX, pinY, 8, 0, Math.PI * 2); ctx.fill();
      // labels/badge
      ctx.fillStyle = col; ctx.globalAlpha = s.spark ? 1 : 0.9; rr(ctx, cx - 55, topY - 84, 110, 30, 8); ctx.fill(); ctx.globalAlpha = 1;
      txt(ctx, s.id + "号缸 · " + s.strokeLabel, cx, topY - 69, { align: "center", size: 13, color: "#061220", bold: true });
      txt(ctx, String(s.id), cx, topY + cylH + 28, { align: "center", size: 16, bold: true, color: "#93c5fd" });
      txt(ctx, s.phaseDeg.toFixed(0) + "°", cx, topY + cylH + 48, { align: "center", size: 11, color: "#8fa5c0" });
      if (s.spark) { txt(ctx, "★ 点火/做功", cx, topY - 100, { align: "center", size: 12, color: "#fde047", bold: true }); }
    });
    // bottom legend
    txt(ctx, "各缸相位偏移：1号0° · 3号540° · 4号360° · 2号180°（phase=(θ+offset) mod 720）", 120, 565, { size: 12, color: "#8fa5c0" });
    txt(ctx, "1/4 活塞同相，2/3 活塞同相且与 1/4 相反；每 180° 有一缸点火 → 1-3-4-2", 120, 588, { size: 12, color: "#8fa5c0" });
  }

  function draw(ctx, state) {
    const theta = ((Number(state.theta) % 720) + 720) % 720;
    ctx.clearRect(0, 0, W, H);
    const bg = ctx.createLinearGradient(0, 0, W, H); bg.addColorStop(0, "#081426"); bg.addColorStop(1, "#0d1f35"); ctx.fillStyle = bg; ctx.fillRect(0, 0, W, H);
    // subtle grid
    ctx.save(); ctx.strokeStyle = "rgba(56,189,248,.045)"; ctx.lineWidth = 1;
    for (let x = 0; x < W; x += 40) line(ctx, x, 0, x, H, "rgba(56,189,248,.045)"); for (let y = 0; y < H; y += 40) line(ctx, 0, y, W, y, "rgba(56,189,248,.045)"); ctx.restore();
    drawTimeline(ctx, theta, state.mode);
    if (state.mode === "single") drawSingle(ctx, state, theta);
    else drawFour(ctx, window.EngineCore.fourCylinderStates(theta), theta);
  }

  window.EngineRenderer = { draw, W, H, COLORS, LABELS };
})();
