# 建设 policy（Role A）

本文件说明本仓库如何建设、复用、评估与回滚规则产物，**不包含任何判定逻辑**；
判定逻辑只在 `o2audit_v2/rules/specs/`（数据）与 `o2audit_v2/engine/`（解释器）里。

## 1. 数据与能力分离

- 规则参数（阈值、字段名、文案）只写在 spec 的 `parameters` / `checks[].params`，代码里不出现规则 ID 分支。
- 通行能力（归一化、公历日期、单位换算、集合配对）在 `engine/ops.py` 中按算子注册，由 spec 引用，不绑定单条规则。
- 3.0 与 3.1 只允许 `parameters` 不同，禁止复制两份执行逻辑。

## 2. 版本与产物

- 构建时按 `rule_id@version` 生成冻结产物，产物含 `rule_text_sha256` 与 `sop`，保证"引用/结构化/运行"三者同源。
- `artifact_manifest.json` 记录每个产物的路径与 SHA256；先算产物目录、再写清单，清单不指向自身。
- 版本只由任务字段 `rule_version` 选择，禁止"取最新"或按系统时间选择。

## 3. 能力选择

- 规则表达式优先用已注册算子；新算子必须带单测并登记 `REGISTRY`，否则 spec 编译失败。
- 未登记到 `RULES_PARAMS` 的规则版本禁止构建（防止手滑改了 spec 却没过参数审查）。

## 4. 评估门槛（候选激活）

- 候选产物在保护集上不得新增联合错误，不得新增 error/invalid/missing。
- 反馈集准确率不得低于 baseline；四份对照必须完整（baseline/candidate × repair/protected）。
- 不满足门槛时保留 baseline 并记录 `no_change`。

## 5. 回滚

- `versions/` 只增不改；`pointers.active_for_infer` 指向当前版本。
- 回滚 = 把指针指回旧版本并记录操作人、时间、原因；旧产物字节不动。

## 6. 当前状态（自动生成）

- spec 版本：62 个；已配测试：44 个。
- 台账：`o2audit_v2/rules/ledger.csv`；依赖图：`o2audit_v2/rules/dependency_graph.json`。
