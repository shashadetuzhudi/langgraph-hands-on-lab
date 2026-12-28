/* 课堂演示交互与动画循环 */
(function () {
  const canvas = document.getElementById("engineCanvas");
  const ctx = canvas.getContext("2d");
  const state = { mode: "single", theta: 0, playing: true, rpm: 20 };
  let lastTs = null;

  function setTheta(v) { state.theta = ((Number(v) % 720) + 720) % 720; syncUI(); }
  function syncUI() {
    document.getElementById("angleSlider").value = String(Math.round(state.theta));
    document.getElementById("angleLabel").textContent = "θ = " + state.theta.toFixed(1) + "°";
    document.getElementById("rpmLabel").textContent = state.rpm + " RPM";
    document.getElementById("rpmRange").value = String(state.rpm);
    document.getElementById("playBtn").textContent = state.playing ? "⏸ 暂停" : "▶ 播放";
    document.getElementById("playBtn").classList.toggle("primary", !state.playing);
    document.querySelectorAll(".tab").forEach(b => b.classList.toggle("active", b.dataset.mode === state.mode));
    const sub = state.mode === "single" ? "单缸四冲程 · 进气 → 压缩 → 做功 → 排气" : "直列四缸 · 1-3-4-2 · 每 180° 点火一次";
    document.getElementById("modeStatus").textContent = sub;
  }

  function frame(ts) {
    if (lastTs === null) lastTs = ts;
    const dt = Math.min(0.1, (ts - lastTs) / 1000); lastTs = ts;
    if (state.playing) {
      // 曲轴 RPM：每秒转 rpm/60 圈 → 循环角 720° 每秒增加 rpm*12°
      state.theta = (state.theta + state.rpm * 12 * dt) % 720;
      document.getElementById("angleSlider").value = String(Math.round(state.theta));
      document.getElementById("angleLabel").textContent = "θ = " + state.theta.toFixed(1) + "°";
    }
    window.EngineRenderer.draw(ctx, state);
    requestAnimationFrame(frame);
  }

  document.querySelectorAll(".tab").forEach(btn => btn.addEventListener("click", () => { state.mode = btn.dataset.mode; syncUI(); }));
  document.getElementById("playBtn").addEventListener("click", () => { state.playing = !state.playing; syncUI(); });
  document.getElementById("stepBack").addEventListener("click", () => { state.playing = false; setTheta(state.theta - 10); });
  document.getElementById("stepFwd").addEventListener("click", () => { state.playing = false; setTheta(state.theta + 10); });
  document.getElementById("resetBtn").addEventListener("click", () => { state.theta = 0; syncUI(); });
  document.getElementById("angleSlider").addEventListener("input", e => { state.playing = false; setTheta(Number(e.target.value)); });
  document.getElementById("rpmRange").addEventListener("input", e => { state.rpm = Number(e.target.value); syncUI(); });
  document.getElementById("preset360").addEventListener("click", () => { state.playing = false; setTheta(360); });
  document.getElementById("preset180").addEventListener("click", () => { state.playing = false; setTheta(180); });
  window.addEventListener("keydown", e => { if (e.code === "Space") { e.preventDefault(); state.playing = !state.playing; syncUI(); } });
  syncUI();
  requestAnimationFrame(frame);
})();
