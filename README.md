# SHEIN O2「AI 商品审核官」参赛仓库（o2-audit-v2）

面向 SHEIN AI 创新挑战赛 O2 赛题（执行协议 `1.3.1`）的三人并行工程仓库。采用 **「B 视觉客观取证 → A 声明式规则引擎收敛 + 可插拔 LLM 语义兜底 → C 平台/插件/工作台闭环」** 三层解耦架构。

## 1. 架构与目录所有权（谁拥有谁合并，禁止跨目录直接改代码）

```text
o2-audit-v2/
├── contracts/                  # 【公共冻结契约】第 1 周冻结，变更需双人 Review
│   ├── facts.schema.json       #   [Owner: B] 单页视觉客观事实结构契约
│   └── spec.schema.json        #   [Owner: A] 声明式规则 Spec 与算子依赖契约
├── o2audit_v2/
│   ├── __main__.py             # [Owner: C] CLI 入口（build/infer/annotate/iterate/evaluate/plugins/deliver/serve）
│   ├── official/               # [Owner: C] 官方公开 1.3.1 schemas、哈希与协议校验工具（只读基线）
│   ├── protocol/               # [Owner: C] 安全路径校验、严格 JSON/JSONL 原子读写
│   ├── llm/                    # [Owner: A/C] OpenAI 兼容 LLM 网关（语义解析兜底 + 无 Key 自动离线降级）
│   ├── extract/                # [Owner: B] PNG/JPG/PDF 解码、RapidOCR 封装、矩形/遮挡/连线/图形/矩阵检测
│   ├── facts/                  # [Owner: B] PageFacts 组装器（剥离页眉随机干扰项）
│   ├── annotate/               # [Owner: B] 细粒度标注指令解析与 bbox 提取（联动 A 整单结论）
│   ├── engine/                 # [Owner: A] Spec 编译器、五步三值状态机解释器、原子算子库、反馈守门器
│   ├── rules/                  # [Owner: A] 62 个规则版本 Spec (A 44条 + 合入 B 18条)、传递依赖图、SOP导出
│   ├── build/                  # [Owner: C] 产物冻结、artifact_manifest 生成、增量缓存复用与交付组装
│   ├── store/                  # [Owner: C] SQLite WAL 状态存储与断点恢复队列
│   ├── iterate/                # [Owner: C] 教师反馈安全迭代工作流与保护集晋升门禁
│   ├── plugins/                # [Owner: C] 子进程只读防篡改运行器 + conclusion / evidence / compare / gate 插件
│   └── workbench/              # [Owner: C] FastAPI 后端与五大视图前端页面（P-TASK-01..16）
├── scripts/                    # [Owner: C] 环境初始化、工作台启动、验收与纯净打包脚本
├── tests/                      # 三线独立测试目录
│   ├── specs/                  # [Owner: A] 规则 Spec 与算子单元测试（纯手写 Facts 驱动）
│   ├── facts/                  # [Owner: B] 视觉抽取、几何/矩阵检测与标注单元测试
│   └── platform/               # [Owner: C] CLI 契约、插件隔离、断点恢复、工作台 API 与交付测试
└── docs/                       # 团队分工方案、架构说明与评委验收手册（RUNBOOK.md）
```

## 2. 评委验收与快速运行

完整验收步骤、环境变量与 16 项工作台任务指引请直接查看 **[docs/RUNBOOK.md](docs/RUNBOOK.md)**。

```powershell
# 1. 同步 Python 3.12 锁定依赖
$env:PYTHONUTF8 = "1"
uv sync --python 3.12 --locked

# 2. 运行全量单元测试
uv run --no-sync pytest tests/facts tests/platform -q
uv run --no-sync python -m unittest discover -s tests/specs -t .

# 3. 启动本地 Web 审核工作台（默认 http://127.0.0.1:8876）
powershell -ExecutionPolicy Bypass -File scripts/Start-Workbench.ps1

# 4. 一键生成交付产物并打纯净提交 ZIP（需配置 O2_PACKAGE_ROOT）
powershell -ExecutionPolicy Bypass -File scripts/Pack-Submission.ps1
```

> 说明：程序从当前进程环境变量读取 `O2_PACKAGE_ROOT`、`O2_MODELS_DIR` 及可选 `O2_LLM_*` 配置，不依赖 `.env` 文件；提交 ZIP 严格排除 `.env`、`.venv/`、缓存与官方 `references/`。

## 3. 协作与分支规范

- **分支约定**：`a/rules`（角色 A）、`b/vision`（角色 B）、`c/platform`（角色 C），通过 PR 合入 `main`。
- **提交前缀**：`[A] feat(engine): ...`、`[B] feat(extract): ...`、`[C] feat(build): ...`。
- **详细分工与里程碑**：见 [docs/TEAM-PLAN-V2.md](docs/TEAM-PLAN-V2.md) 与 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。
