# M9 进阶：动态路由与工程化——发动机课堂演示 + 模块编排 Agent

> 2026-12-28。与 `M9_子图与子Agent` 同级。本目录交付两件事：
> 1. **真实课堂演示成品** `demo/`：单缸 + 直列四缸（四冲程、点火顺序 1-3-4-2）离线可用的 Canvas 动态演示；
> 2. **我们自己的编排 Agent** `src/classroom_engine_agent.py`：真实 `qwen4-max` 父 Agent + 5 个薄模块工具（内部直接调用 demo 成品/测试/文件信息，只返回结果），按需路由调用。
> 实验动机/背景说明：[实验背景.md](实验背景.md)。

## 1. 运行课堂演示

直接双击打开：

```text
M9进阶_动态路由与工程化/demo/index.html
```

无需服务器、无需 npm、无外部 CDN；Chrome/Edge 均可（教室电脑离线可用）。操作说明见 [docs/教师使用说明.md](docs/教师使用说明.md)。

## 2. 运行测试

```powershell
# 发动机核心 Node 单测（6 tests）
node "M9进阶_动态路由与工程化\demo\tests\engine_core.test.mjs"

# 编排 Agent 路由 demo（真实 qwen4-max + 5 个模块工具，5 条用例）
cmd /c "run.cmd M9进阶 classroom_engine_agent.py --demo"

# 手动与主 Agent 对话
cmd /c "run.cmd M9进阶 classroom_engine_agent.py"
```

> `run.cmd` 按章节前缀匹配目录：`M9进阶` 会匹配 `M9进阶_动态路由与工程化`，脚本在其 `src/` 下。

## 3. 实测结果摘要

- **Node 核心测试 6/6 PASS**：单缸冲程边界 0/180/360/540/720、活塞 TDC/BDC、气门升程、点火；四缸 1-3-4-2 间隔 180°、1&4同相、2&3同相且与1&4反向、每缸 720° 四冲程齐全；
- **JS 语法检查**：`engine_core.js`/`core_cli.js`/`render.js`/`app.js` 全部 `node --check` 通过；
- **编排 Agent 路由 demo 5/5 route_ok**（真实 qwen4-max）：
  - RC01 规范 → `inspect_spec`
  - RC02 单缸 360° → `single_cylinder`
  - RC03 四缸 540° → `four_cylinder`
  - RC04 QA → `run_demo_qa`
  - RC05 使用方式 → `get_demo_info`
- 记录：`output/agent_trace.jsonl`、`output/eval_report.json`、`output/classroom_engine_agent.log`。
- 浏览器 headless 截图在当前桌面环境因 Edge 沙箱/缓存目录访问限制失败（非页面错误）；请老师/本机 Chrome/Edge 手动打开 `demo/index.html` 做最终视觉验收。

## 4. 目录结构

```text
M9进阶_动态路由与工程化/
├─ demo/
│  ├─ index.html / styles.css
│  ├─ src/engine_core.js       # 纯函数相位/冲程/单缸/四缸（浏览器+Node共用）
│  ├─ src/core_cli.js          # Node 子进程入口：给 Python 模块工具返回 JSON 结果
│  ├─ src/render.js / app.js   # Canvas 剖视渲染、控制/动画
│  └─ tests/engine_core.test.mjs
├─ src/
│  ├─ module_tools.py          # 5 个薄模块工具（调用 demo 成品，只返回结果）
│  └─ classroom_engine_agent.py # 真实 qwen4-max 主 Agent + --demo路由评估 + 交互
├─ data/
│  ├─ module_registry.json     # 模块/角色/权限/验收契约
│  ├─ golden_cases.json        # 黄金夹具
│  └─ routing_cases.jsonl      # 5 条路由用例
├─ docs/
│  ├─ 工作流程与模块拆解.md
│  ├─ 验收标准与测试报告.md
│  └─ 教师使用说明.md
└─ output/                     # trace/eval/日志
```

## 5. 模型口径与边界

- **教学级运动学**：四冲程汽油机，循环 720°；进气 0-180°、压缩 180-360°、做功 360-540°、排气 540-720°；四缸点火顺序 1-3-4-2、间隔 180°、相位偏移 `{1:0, 2:180, 3:540, 4:360}`（`phase=(θ+offset) mod 720`）；气门升程为正弦教学简化，点火窗口为做功上止点 ±5°；
- **不做** CFD/燃烧热力学、真实硬件在环、真实发动机台架；不接真实发邮件/扣费/外部副作用；
- 模块工具只读 demo 成品（Node 子进程/测试/文件信息），无 API key 需求；不联网；
- 子模块输出不直接当真理：确定性核心由 Node 黄金断言验证，Agent 输出只作为编排/解释，结果必须来自工具返回；
- 本目录目前仅本地，尚未上传 GitHub；待最终手动浏览器视觉验收/确认后再决定是否脱敏上传。
