# 变更影响分析（A-INCR-02）

> 目的：任何一次"改能力"都能回答两个问题——**哪些规则必须重建**、**哪些规则可以复用原产物哈希**。
> 数据来源：`o2audit_v2/rules/dependency_graph.json`（由 `scripts/gen_ledger_docs.py` 从 spec 的 `operator_dependencies` 生成，不手写）。

## 1. 图的结构

```json
{
  "rules": { "R041@3.0": ["two_face_weights"] },
  "ops":   { "two_face_weights": ["R041@3.0"] },
  "reuse": { "R041@3.0": { "R007@3.0": ["model_matches"] } }
}
```

- `rules`：规则键 → 执行时调用的算子。算子只能来自 `engine.ops.CHECKS`，spec 里写错名字编译期就会失败。
- `ops`：算子 → 直接依赖它的规则键。**这就是"改算子"的传递闭包**：算子之间不存在互相调用，
  所以从算子出发的影响面恰好是反向边的一跳，不存在更深的传递路径。
- `reuse`：规则键 → 与它共享算子的其它规则及共享算子名。用于回答"改这条规则要不要连带重跑别的规则"，
  也是 A-REUSE-02 里"复用边界可解释"的证据。

## 2. 两种查询

```bash
# 改了共享算子（比如 carrier 的判定条件）
python scripts/impact.py --ops carrier
#   rebuild: B001@3.0, B001@3.1
#   reuse:   其余 42 条（产物哈希可原样复用）

# 改了一条规则（比如 R041 的 1% 容差）
python scripts/impact.py --spec R041@3.0
#   dependencies: two_face_weights
#   shared_rules: （没有其它规则共享该算子）
```

`--check` 比对图与 spec 目录，返回非零表示图过期（可以放在 build 前当 gate）：

```
{"ok": true, "stale": [], "missing": [], "extra": []}
```

## 3. 边界（诚实说明）

- 算子之间互相独立，所以本图没有"算子 → 算子"的多跳路径；若将来某算子内部调用另一个算子
  （例如 `two_face_weights` 复用 `weights_order`），必须把被调用者写进该规则的
  `operator_dependencies`，否则影响面会被低估。`tests/test_dependency_graph.py` 会校验
  每条边都指向已注册算子，但不校验运行时的隐式调用——这一点靠 code review。
- 图只覆盖已有 spec 的 44 条规则；B 族的 18 条（R001—R006、R019—R030）在 spec 落地后
  重跑 `scripts/gen_ledger_docs.py` 会自动并入。
- `ledger.csv` 的 `status` 影响图的可信度：`tested` 才代表该规则有测试兜底，`spec_ready`
  只代表能构建。影响分析不区分这两者，重建时以 ledger 为准。
