# 手工改动记录（A-REUSE-02 第 4 项）

> 评分要求原文（`02_协议与评分/验收项目与评分细则.md`，A-REUSE-02）：
> "复用边界可解释，人工改动可核对 … 手工修改次数与 diff 一致。"
>
> 本文回答三件事：**哪些东西是人写的**、**哪些必须是脚本生成的**、**怎么核对**。

## 1. 分工线

| 类别 | 内容 | 谁产出 | 能否手改 |
|---|---|---|---|
| 人写 | `o2audit_v2/engine/*.py`（算子/解释器/编译器/守门器） | A | 可以，但必须配测试 |
| 人写 | `o2audit_v2/rules/specs/*.json`（44 份） | A | 可以，改完重跑生成器 |
| 人写 | `tests/**/*.py` | A | 可以 |
| 人写 | `contracts/*.json` | A+B 共同 | 需三方同步（见对齐文档） |
| 生成 | `o2audit_v2/rules/ledger.csv` | `scripts/gen_ledger_docs.py` | **禁止** |
| 生成 | `o2audit_v2/rules/dependency_graph.json` | `scripts/gen_ledger_docs.py` | **禁止** |
| 生成 | `docs/sop/*.json`（44 份） | `scripts/export_sop.py` | **禁止** |
| 生成 | `docs/sop-B001-3.0.md`、`-3.1.md`、`docs/policy.md` | `scripts/gen_ledger_docs.py` | **禁止** |
| 生成 | `tests/contrast/export/*` | `scripts/export_contrast_bundle.py` | **禁止** |

生成物都在 git 里，因此"被手改过"会直接表现为"重跑脚本后 `git status` 出现改动"。

## 2. 核对方法（一条命令）

```bash
python scripts/check_generated.py
# OK：7 个生成路径与脚本输出一致。
# 或：列出漂移文件 + 修复命令
```

`tests/test_generated_artifacts.py` 把这条检查接进了 `unittest discover`，所以
"生成物被手改"会让整个测试套件失败，而不只是一个 CI 步骤失败。

## 3. 手工改动台账（A 从骨架到 44 条 spec 的完整过程）

基线：`6e0c814 chore: initialize o2-audit-v2 3-role architecture skeleton`（B/C 搭建的空骨架，
32 个 .py、267 行、20 处 `NotImplementedError`、0 份 spec）。之后 9 个提交全部由 A 完成：

| 提交 | 内容 | 为什么这样切 |
|---|---|---|
| `d74ad42` | 46 个共享算子 + 五步解释器 + 编译器 + 反馈守门 | 引擎先于 spec：没有可执行的算子，spec 就是死文档 |
| `a3d1db9` | 44 条规则 spec（B001×2 + F02/F03/F06—F10） | 按规则族分 7 批写，每批写完立刻跑该批测试 |
| `f44f164` | 202 个规则测试 + 手写 facts 契约 | 测试与 spec 同批提交，避免"只有 spec 没有验证" |
| `a3181c1` | 台账/依赖图/SOP(md)/policy + A-B-C 接口对齐 | 收尾文档，全部由脚本从 spec 生成 |
| `0f15014` | 公开集反向验证工具 + 编译器识别"毫米"写法 | 用真实 gold 反查规则逻辑，抓到 B001 编译 bug |
| `70d118b` | 49 组/102 单元对照组 + 官方口径导出 | 补 TEAM-PLAN-V2 W5 漏项（8 分） |
| `f234ac7` | 官方 SOP/policy 模板导出 + 44 份 JSON | 把 SOP 从 md 升级成官方七字段结构（B-SOP-01） |
| `149bed4` | 依赖图复用边界 + 影响分析 | A-INCR-02：改算子→重建集合/复用集合 |
| 本次 | 手工改动核对工具 + 18 条视觉 spec 骨架 | A-REUSE-02 第 4 项 + 第 5 项 |

累计改动（`git diff --stat 6e0c814..HEAD`）：**164 files changed, 17875 insertions(+), 49 deletions(-)**。

## 4. 诚实说明

- 44 条 spec **不是**从规则正文机器生成的：正文只提供 `source_quotes` 与参数校验，判定逻辑由人写进 `checks`。
  自动化的是"参数与正文交叉校验"（`compiler._verify_thresholds`）和"产物生成"（台账/依赖图/SOP）。
- 3.0 与 3.1 只差 `parameters`，复制逻辑会被 `tests/test_spec_matrix.py` 之类的一致性检查发现（两版本
  `operator_dependencies` 必须相同）。
- 本次"18 条视觉 spec"由 A 代写骨架（B 的实现未到位），已在其 `clarifications` 里标注
  "字段依赖待 B 确认"，B 接手后改动也会按本台账登记。
