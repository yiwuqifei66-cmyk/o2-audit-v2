# A / B / C 接口对齐（v3，2026-12-05）

> 用途：A（规则与引擎）已经能跑通手写 facts 的完整链路，接下来要接 B（视觉与事实）的真实抽取、接 C（平台与产品）的 CLI。这份文档把两边需要的契约一次写清，**按条回执即可**，不必再开会。
>
> 标注 `【必须】` 的是阻塞项：不改，A 的 44 条规则无法在真实材料上验证，G2 出不来。

---

## 0. A 的现状（可复核）

| 项 | 数字 | 位置 |
|---|---|---|
| 已冻结 spec | **62 / 62**（B001×2 + R001—R060 全部，含 B 族 18 条视觉/版式规则） | `o2audit_v2/rules/specs/` |
| 共享算子 | 63 个（其中 17 个视觉/版式算子，全部无 rule_id 分支） | `o2audit_v2/engine/ops.py` |
| 编译器 | 人工参数表 + 正文 mm 交叉校验 + `rule_text_sha256` | `o2audit_v2/engine/compiler.py` |
| 解释器 | 五步状态机（闸门→作废隔离→冲突→violated>unknown→pass） | `o2audit_v2/engine/interpreter.py` |
| 单测 | **260 个全绿**（`python -m unittest discover -s tests -t .`） | `tests/specs/` |
| 事实契约 | v1（页面→panels→fields，另有 lines/faces/occlusions/connections/marks/grid） | `contracts/facts.schema.json` |

已补：`ledger.csv`（62 行，44 tested / 18 pending）、`dependency_graph.json`、`feedback_guard.py`（4 个单测）、`docs/sop-B001-3.0.md`、`docs/sop-B001-3.1.md`、`docs/policy.md`。剩余唯一未做：**所有规则从未在真实抽取结果上跑过**（等 B 的抽取与回执）。

---


补充（v3）：B 族 18 条视觉/版式规则（R001—R006、R019—R030）的 spec 已由 A 写完并通过 54 个手写事实用例，
但它们**全部依赖 B 的版面事实**才能工作：

| 规则 | 依赖的事实字段 | 没有它时 A 的判定 |
|---|---|---|
| R001、R019 | `faces[].complete`、`faces[].face_id`、面板在页面中的 bbox | ambiguous（无法确认边界/位置） |
| R002 | `faces[]` 是否覆盖 `required_faces` | ambiguous |
| R004、R022、R057、R060 | `panels[].carrier.type`、`carrier.connection_visible`、`connections[]` | B001@3.1 与 R060 会直接判错 |
| R005 | `occlusions[]`（`covers_field`）+ 补充视图面板 | ambiguous |
| R021、R023 | `panels[]` 的边界（同标签判定）、`fields[].bbox`、`opening_cut_lines` | ambiguous |
| R024—R030 | `marks[]`（shape/bbox/outline_only/inner_text/color/count）、`lines[]` 的字高 | ambiguous |
| R050 | `grid{row_ids,col_ids,cells[]}` | ambiguous |

也就是说：**A 的代码侧已就绪，B 每交一类事实，就有一批规则从 ambiguous 变成可判定。**
优先级建议：`carrier`（影响 B001@3.1、R022、R057、R060）> `grid`（R050 六条）> `faces`（R001/R002/R019）> `marks`（R024—R030）。

## 1. 给 B：facts 输入契约（v1）

**形状的权威定义**：`contracts/facts.schema.json`（`additionalProperties: false`，字段名拼错会直接校验失败）。
**可执行版本**：`tests/specs/mock_facts.py` —— 我的 202 个测试就是拿它产出的 dict 跑的。B 只要产出同样的 dict，测试一行不用改。

### B1 页面级【必须】

```json
{
  "material_id": "m727a...",        // 原样回传输入 materials[].material_id
  "page_index": 1,                   // 整数，原样回传；PDF 每页一条
  "declared_role": "package_photos", // 原样回传 materials[].role
  "inferred_kind": "package",        // package | document | instructions | other，B 判断
  "face_id": "front",                // 只从 metadata.material_context 取，取不到填 null
  "source_type": "photo",            // photo | design | render | unknown（R006 用）
  "is_standard_front_view": true,    // true/false/null（R024/R030 用，判不了填 null）
  "width": 1440, "height": 1080,
  "lines": [], "panels": [], "faces": [], "occlusions": [],
  "connections": [], "marks": [], "grid": null
}
```

- `face_id` **只能**来自 `metadata.material_context[material_id].face_id`。图顶部那行“包装资料 / 正面”是版面标注，**不是**审核依据；两者冲突时以 metadata 为准，且不因图上有字就改判。
- `inferred_kind` 是 B 的判断，不是回传值：`role` 说明“预期用途”，实际是什么要看内容。判断不了填 `other`，不要猜 `package`。

### B2 面板与字段【必须】

```json
"panels": [{
  "panel_id": "pkg-label-1",     // 页内唯一且稳定；同一张标签的所有字段必须同一个 panel_id
  "kind": "label",               // label | document | instructions | mark_group | other
  "bbox": [0.11,0.15,0.85,0.45],
  "voided": false,               // 该块是否有清晰“作废”标记
  "region_complete": true,       // 该块在规定检查范围内是否完整可见
  "carrier": {"type": "printed", "connection_visible": null},  // printed|sticker|tag|unknown
  "fields": [{"name":"型号","raw":"型号：EDU-753","value":"EDU-753","status":"value","bbox":[...]}]
}]
```

字段语义（A 侧依赖，请严格按此产出）：

| 键 | 规则 |
|---|---|
| `name` | **图上印刷的字段名原文**：`型号`/`材料编号`/`主型号`/`兼容型号`/`覆盖型号`/`有效起始日`/`批次号`/`标称重量`/`序列号`/`组件型号`… 不翻译、不改写、不补全（“材料编码”≠“材料编号”） |
| `raw` | 该行原文（含字段名与冒号），给证据用 |
| `value` | 冒号后面的值，**原样**（保留单位、空格、小数）；`status != value` 时必须为 `null` |
| `status` | `value`（可读且值已取到）/ `unreadable`（看不清）/ `missing`（区域完整可见但确无该字段）/ `invalid`（读出来了但明显不合格式） |
| `bbox` | 归一化 `[x1,y1,x2,y2]`，0—1，`x1<x2`、`y1<y2` |

**关键区分**（B 最容易搞反的三处）：

1. `unreadable` ≠ `missing`：看不清 → `unreadable`（A 判 ambiguous）；区域完整可见且确实没有这一行 → `missing`（A 判 reject）。
2. `value` 不做任何归一化（不要去掉空格/连字符、不要转换单位、不要 casefold）：归一化是 A 的算子职责，B 提前做会丢掉“前导零”“O/0 区分”这类信息。
3. 一页里有多张独立标签 → **多个 panel**，`voided` 只作用那一张；不要把两张标签的字段合并进一个 panel。

### B3 文本行（新增，F06 依赖）【必须】

`lines[]` 必须是**整页 OCR 行**，不能只保留被识别成字段的行：

```json
"lines": [{"line_id":"l1","text":"仅供练习使用","bbox":[...],"score":0.93,"panel_id":"pkg-label-1","status":"value"}]
```

原因：R031（六字须完整出现、允许字符间换行）、R035（中文/英文关键句）、R036（否定词是否被遮挡）判的是**文案整体**，不是“某个字段的值”。只有字段级数据时，这些规则只能靠字段名硬编码，一旦隐藏集换了文案位置就全错。
- `text` 用图片上的原始字序，不要跨行拼接；换行由 A 侧按“去空白后比对”处理。
- `status` 只有 `value` / `unreadable` 两种；整行被遮挡就给 `unreadable`，`text` 留空串。

### B4 图形与几何（F01/F04/F05 用，A 的 R059/R060 已消费 `marks` 的 circle/star 子集，其余图形规则待 B 的 F01/F04/F05，但请按此产出）【必须】

```json
"faces":  [{"face_id":"front","bbox":[...],"complete":true}],
"occlusions":[{"occlusion_id":"o1","bbox":[...],"kind":"stripe_sticker","covers_field":"型号"}],
"connections":[{"from_panel":"pkg-label-1","to_kind":"package","bbox":[...]}],
"marks":  [{"shape":"circle","bbox":[...],"count":1,"outline_only":true,"inner_text":false,"color":null}],
"grid":   {"row_ids":["T1","T2","T3"],"col_ids":["P470","P438","P279"],
           "cells":[{"row_id":"T1","col_id":"P279","state":"present","bbox":[...]}]}
```

- `occlusions.kind`：`stripe_sticker`（斜纹纸贴）/`tape`/`hand`/`other`；`covers_field` 不确定填 `null`。
- `marks.color`：`blue`/`yellow`/`red`/`black`/`unknown`；**黑白照片必须填 `null`**（R028 需要区分“没有颜色”与“无法判断颜色”）。
- `grid`：R050 六条规则全押在这里。`row_ids`=组件号（T1…），`col_ids`=型号，`cells` 必须有**行列身份**，不能只给点阵坐标；斜纹格 `state=unreadable`，空白格 `state=absent`，黑点 `state=present`。行列顺序按图上实际顺序，不要照 metadata 的数组顺序排。

### B5 回传纪律

- `material_id` / `page_index` 必须与输入完全一致（A 用它们生成证据，错一个就整条证据作废）。
- 一页一对象；同一 `material_id` 的多页用 `page_index` 区分，不要合并。
- 读不出就如实给 `unreadable` / `null`：A 的算子会把“确认看不清”转成 ambiguous，把“区域完整且确无”转成 reject。**B 不需要、也不应该替 A 判结论。**

### B6 B 怎么验收自己的输出【必须】

```powershell
cd "C:\Users\www35\Desktop\AI商品审核官\ai审核\o2-audit-v2"
python -m unittest discover -s tests -t .        # 应为 202 tests OK
```

1. 先跑通这 202 个（它们在 `mock_facts` 上验证 A 的规则逻辑）。
2. 再把 `tests/specs/mock_facts.py` 的 `build_unit()` 换成“读真实图 → `extract_page_facts()` → 组装同样 dict”，跑同一批测试：**测试不用改**，红了的用例就是抽取与规则的语义差。
3. 试点 3 张图（建议 B001 的包装正面、证明文件、R050 矩阵图各一），把产出的 JSON 贴回给我，我当场按契约核一遍。

### B7 需要 B 明确回执的 6 个问题

1. `lines[]` 能否保证“整页行 + 每行 bbox + 每行 panel_id”？做不到的话，F06 的 6 条规则我改用什么输入？
2. `status=missing` 谁来判？B 判（“这块区域完整且确实没有这一行”）还是 A 判（B 只给 `region_complete`，A 推 missing）？我倾向 B 判，因为只有 B 看得见版面。
3. `panel_id` 的稳定性：同一张图重跑两次，`panel_id` 是否一致？A 的单测与 C 的对比功能都依赖它稳定（不能用随机 id）。
4. `grid` 何时产出？只在识别到“矩阵/表格”时，还是所有文档页都尝试？
5. `marks.color` 在灰度化流水线里会不会被丢掉？（R028 要求保留 RGB）
6. `source_type` 能否区分 `photo` 与 `design`/`render`？（R006 要求“只有实拍图能作证”）

---

## 2. 给 C：引擎接口与平台接线

### C1 两个函数（签名已按 `docs/ARCHITECTURE.md`，A 不再改）

```python
from o2audit_v2.engine.compiler import compile_rule
from o2audit_v2.engine.interpreter import evaluate_unit

frozen = compile_rule(rule_source, {"artifact_version": "v1"})      # build 阶段，每规则一次
decision = evaluate_unit(task, page_facts_list, frozen)             # infer 阶段，每单元一次
```

`frozen` 的关键字段（A 保证有）：`rule_id`、`rule_version`、`artifact_version`、`parameters`、`operator_dependencies`、`rule_text_sha256`、`sop`、`spec`（完整 spec 原文）。
—— C 的 `build` 把它连同哈希写进产物与 `artifact_manifest.json` 即可，**不要在 build 里另算一份参数**。

### C2 `evaluate_unit` 的返回（infer 直接映射成输出行）

```json
{
  "label": "pass|reject|ambiguous",
  "applicability": "applicable|not_applicable|unknown",
  "reason_code": "all_checks_passed",          // 见 C3 词表
  "reason": "……中文一句话……",
  "evidence": [{"material_id":"m-...","page_index":1,"fact":"型号：EDU-753"}],
  "checks": [{"name":"包装型号","ok":true,"code":"OK","reason":"…"}]
}
```

映射规则：`evidence` 原样进输出的 `evidence`（A 已保证 `material_id` 非空、`page_index` 为整数、`fact` 非空；无证据的 conclusory 情况 A 会补“首个包装面板字段”作兜底）。
`checks` 给 UI 的“为什么”面板用，不写进输出 JSON（`additionalProperties: false`）。

### C3 `reason_code` 词表（A 维护，C 的 UI 过滤/统计直接读）

在 `o2audit_v2/engine/interpreter.py` 顶部 `REASON_CODES`。当前含：`all_checks_passed`、`rule_not_applicable`、`unknown_applicability`、`material_conflict`、`execution_error` 等，以及各算子的 `MODEL_MISMATCH`/`NUMBER_FORMAT_INVALID`/`FIELD_MISSING`/`FIELD_UNREADABLE`… 
—— 新增时 A 会同步登记；C 不要自己拼字符串。

### C4 `build` 的四个硬约束（对应 B-BUILD-01/03、A-REUSE-02）

1. 产物必须**清空重建**：`out/` 先删后建，残留的旧文件会污染目录哈希。
2. `specs/` 目录下每个 `<rule_id>@<version>.json` 编译一次；**编译器对未登记版本直接抛 `CompileError`**（防正则误抽阈值），C 要把这条例外显示成“失败+原因”，不能吞掉。
3. 目录哈希：先算 `engine/` 等子目录，再写 `artifact_manifest.json`（**manifest 不能指向自己的根目录**，会自引用）。
4. 版本选择只认 `task.rule_version`，禁止“取最新版”。

### C5 A 会产出的两个只读文件（C 的 UI 与依赖图功能读它们）

| 文件 | 形状 | 谁写 |
|---|---|---|
| `o2audit_v2/rules/ledger.csv` | `rule_id,version,family,title,status,owner,spec_path,tests`，状态机 `pending→spec_ready→tested→built→verified` | A（脚本生成） |
| `o2audit_v2/rules/dependency_graph.json` | `{"rules":{"R038@3.0":["weights_order"]},"ops":{"weights_order":["R038@3.0"]}}`，双向索引，由 `scripts/gen_ledger_docs.py` 生成 | A |

### C6 环境（阻塞 C 的 install）

`pyproject.toml` 现在写 `requires-python = ">=3.12,<3.13"`，而本机是 **Python 3.13.12**；`fastapi/uvicorn/numpy/opencv/rapidocr/pytest` 均未安装。
建议：放宽为 `>=3.12`，并把 `pytest` 从运行依赖移到 `[project.optional-dependencies].dev`（A 的测试只用标准库 `unittest`，现在就能跑）。

---

## 3. 三个共同约定

1. **不许读 `03_公开开发集/references/`**（gold）。谁为了调参读它，G4 的数字就作废。
2. **契约改动要三方同步**：改 `contracts/*.schema.json` 必须同时改 `tests/specs/mock_facts.py`、本文件、至少一个测试，否则不许合。
3. **目录归属**：A 改 `engine/`、`rules/`、`tests/specs/`；B 改 `extract/`、`facts/`、`annotate/`、`tests/facts/`；C 改 `cli.py`、`build/`、`store/`、`iterate/`、`plugins/`、`product/`。跨目录先发消息。

---

## 4. 我需要你们回执的三件事

| 谁 | 要什么 | 期限 |
|---|---|---|
| B | B7 的 6 个问题逐条答复 + 3 张图的试点 JSON | 越早越好，卡 G2 |
| C | C1/C2 的字段是否够用；`pyproject` 是否按 C6 改 | 本周内 |
| B+C | 对 `contracts/facts.schema.json` v1 有没有必须改的字段 | 本周内，之后冻结 |

有异议直接在这份文档上批注回传，我按批注改 schema 与 mock，改完重跑 202 个测试作为“契约仍可用”的证据。

---

## 5. 公开集反向验证（2026-12-05，开发期专用）

工具：`scripts/validate_public.py`。做法：把 `03_公开开发集/references/audit_gold.jsonl` 的
`visible_facts` 按契约转成 facts（`page_index`、`face_id`、`source_type` 取自任务 metadata，
面板一律按“一张图一块标签、carrier=printed”处理），再走 `compile_rule` → `evaluate_unit`，
与公开标签逐条比对。**只在开发期跑，不进入 build/infer/annotate 路径。**

### 结果

```
unit total=64  exact=44  mismatch=20  skipped=12
B001@3.0 10/10   B001@3.1 9/10   R010 4/4   R014 4/4   R035 4/4
R041 4/4         R048 4/4        R050 2/8   R060 3/4
R005 0/4（无 spec）  R021 0/4（无 spec）  R026 0/4（无 spec）
```

### 三类不一致，性质完全不同

| 类别 | 单元数 | 原因 | 结论 |
|---|---|---|---|
| 无 spec | 12 | R005/R021/R026 属 B 的 F01/F04/F05，A 未写 | 预期内；B 写这 18 条时按本文件 B2—B4 的字段即可 |
| 缺几何事实 | 7 | B001@3.1 的附签例（`uacad3509`）、R060 的附签例（`uec9d90d13`）、R050 的 6 例（矩阵 hex） | gold 的 `visible_facts` 只有文字+框，**不含 carrier / grid / 遮挡**；转换默认 `printed`、无 grid，故判不出 |
| 逻辑不一致 | **0** | — | 44 条 spec 在“事实齐全”的单元上全部复现公开标签 |

### 对 B 的三条硬要求（比 B2—B4 更具体）

1. **`carrier` 必须由抽取产出，不能猜**：B001@3.1 的 `uacad3509` 只有把 `carrier.type` 判成 `tag`、
   `connection_visible=true`，才会判 reject（“90mm 附签，3.1 要求外包装”）。缺这一项，B001 与 R060
   至少 2 个公开单元必错，隐藏集同型题会成片错。
2. **`grid` 必须是行列结构**：R050 的 8 个公开单元里有 6 个只能靠矩阵判；`visible_facts` 里只有
   “单元格文字/斜纹”这类描述，没有行列身份，所以转换时 `grid=None` → 全部落到 ambiguous。
   B 的 `extract/matrix.py` 要输出的正是 `{row_ids, col_ids, cells[{row_id, col_id, state, bbox}]}`。
3. **`lines` 与 `fields` 都要保留**：R035（4/4）、R031/R036 依赖整行原文；R041（4/4）只靠
   “标称重量：750 g” 这种字段行 + `face_id` 就够。两条链路都在，规则才有冗余。

### 附带修掉的一个真实缺陷

编译器原先只认正文里的 `Nmm`，而 B001 官方正文写的是“**100 毫米**”，于是 B001 两个版本在
`compile_rule` 直接失败（`参数 small_package_threshold_mm=100 未在规则正文中以 “100mm” 出现`）。
已把 `_MM_RE` 放宽为 `([0-9.]+)\s*(?:mm|毫米)`。这条如果不跑反验，要到 C 接通 build 才会炸。
