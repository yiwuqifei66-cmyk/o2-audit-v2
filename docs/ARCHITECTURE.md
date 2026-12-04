# 系统架构与模块边界规范（Architecture & Interfaces）

## 1. 核心分层与数据流向

```text
[C 平台入口: CLI / FastAPI Workbench]
       │
       ├── 1. 加载指定版本冻结产物 (artifact_manifest.json + rules/*.json)
       │
       ├── 2. 适用性前置闸门 (A: engine/interpreter.py)
       │      └─ 若已知条件不适用 -> 短路返回 pass + not_applicable (无需读图)
       │
       ├── 3. 客观视觉取证 (B: extract/* -> facts/builder.py)
       │      └─ 输入: PNG/JPG/PDF + page_index (+ 可选 retry_ocr)
       │      └─ 输出: PageFacts JSON (严格满足 contracts/facts.schema.json)
       │
       ├── 4. 规则算子推理与可插拔 LLM 语义兜底 (A: engine/* + llm/gateway.py)
       │      ├─ 坐标、几何、公历、Decimal 换算、0/O 区分 -> 100% 走确定性算子
       │      └─ 非常规句式抽取 / 标注自然语言指令 / 教师反馈审查 -> 可选走 LLM Gateway (无 Key 自动降级)
       │
       └── 5. 协议守门、落盘与插件评估 (C: protocol/*, plugins/*, store/*)
              └─ 经 official/contracts.py 校验后原子写出 predictions.jsonl / trace.jsonl
```

## 2. LLM 网关（`o2audit_v2/llm/gateway.py`）使用红线

1. **只做语义理解，绝不编造坐标或跳过算子**：
   - 严禁让 LLM 凭空输出 `bbox` 浮点数；若需辅助抽取非常规排版的字段，只允许传入带 `line_id` 的 OCR 行列表，由 LLM 返回匹配的 `line_id` 与结构化文本，坐标一律取自真实 OCR 行框。
   - 严禁让 LLM 直接覆盖规则的数值计算、日期闭区间或适用性逻辑。
2. **必须支持优雅离线降级**：
   - 未配置 `OPENAI_API_KEY` 或 `model` 为空时，`llm/gateway.py` 必须返回明确的离线未启用状态，调用方自动回退到本地确定性逻辑，**不得抛出未捕获异常导致单据变成 `execution_status="error"`**。
   - 若显式配置了远程模型但调用超时/5xx 故障，需如实向上抛出网络/模型异常，由 C 层按赛题协议记录为 `execution_status="error"`（严禁用 `ambiguous` 掩盖工具故障）。
3. **无敏感信息泄露**：
   - `trace.jsonl` 与构建产物中只允许记录模型名称、Prompt 摘要、耗时与 Token 用量，**严禁将 `OPENAI_API_KEY` 写入任何日志、构建产物或提交包**。

## 3. 跨模块接口交接点

| 接口位置 | 提供方 | 调用方 | 输入 | 输出 |
| :--- | :---: | :---: | :--- | :--- |
| `facts/builder.py::extract_page_facts` | **B** | **C / A** | 材料路径、页码、`retry_ocr` | 符合 `facts.schema.json` 的 `dict` |
| `engine/compiler.py::compile_rule` | **A** | **C (`build`)** | 原始规则行 `dict`、全局 `config` | 冻结规则产物 `dict` + 算子依赖列表 |
| `engine/interpreter.py::evaluate_unit` | **A** | **C (`infer`/`annotate`)** | `task`、`list[PageFacts]`、冻结规则产物 | `Decision(label, applicability, reason_code, reason, evidence)` |
| `annotate/runner.py::locate_target` | **B** | **C (`annotate`)** | `PageFacts`、`target` 指令、冻结规则参数 | `(value, status, bbox)` |
| `engine/feedback_guard.py::review_feedback_item` | **A** | **C (`iterate`)** | 教师建议项、规则原文、基线/候选观测对比 | `accept / reject / defer` 决策与原文引用 |
