# B（视觉与事实）任务清单

> 版本：v1（2026-12-05）　读者：B 角色
> 配套文档：[A-B-C 接口对齐](A-B-C-接口对齐.md)（契约全文）、[`contracts/facts.schema.json`](../../contracts/facts.schema.json)（机器可读）
> 一句话：**A 已经能"读到事实之后的判断"，缺的是"从图片读出事实"这一层。B 的任务就是把图片变成 PageFacts，再把 42 个标注目标填出来。**

---

## 1. 你的活值多少分

| 评分项 | 分数 | 与 B 的关系 |
|---|---|---|
| 基础 5 个单元的标注证据（42 个目标） | 7 | **全归 B**（值 + 类型 + status + label + 材料 + 页码 + 区域 IoU≥0.5 全对才得分） |
| 进阶质量（60 条规则的 Q） | 20 | 一半以上规则依赖 B 的事实；事实缺一项，对应规则只能判 ambiguous |
| 进阶覆盖（有效交付规则数） | 4 | 每条规则要有"可执行产物 + 正确哈希 + 可回查 trace"，抽取不可执行就不算覆盖 |
| B 族的 18 条规则（R001—R006、R019—R030） | 含在上面 | spec 已由 A 写好，**只差 B 的事实** |

反过来说：**B 的产出直接决定 A 写的 62 条 spec 能不能作数。** 目前 62 条全只在手写 facts 上验证过，一条都没在真实图片上跑过。

---

## 2. 你要产出两样东西

### 2.1 抽取器：图片 → PageFacts

```python
# o2audit_v2/facts/builder.py（签名已冻结，C 会按它调用）
def extract_page_facts(
    material: dict,          # 任务 materials 里的一项（含 material_id/relative_path/page_index）
    material_context: dict,  # metadata.material_context[material_id]，可能为空 dict
    data_root: Path,         # relative_path 的解析根 = 任务 JSONL 所在目录
    *,
    retry_ocr: bool = False, # True 时对低置信/不可读区域换参数重读一次
) -> dict                    # 一页 → 一个 PageFacts（形状见 §3）
```

- 输入只有"这一页"，**不要跨页偷看**；同一材料多页就调多次。
- `data_root` 一定是任务 JSONL 的目录，不是程序目录（官方约定）。
- 允许失败：抛异常或返回 `inferred_kind="unknown"` + 空 panels，A 会把它当"证据不足"而不是判违规。

### 2.2 标注器：42 个目标 → 8 字段

```python
# o2audit_v2/annotate/runner.py（签名已冻结）
def locate_target(
    page_facts: dict,          # 2.1 的产物
    target_instruction: str,   # 如"提取指定材料中的型号完整文本行，包含字段名"
    rule_params: dict,         # 该规则 spec 的 parameters（如阈值）
) -> tuple[str | None, str, list[float]]:  # (value, status, bbox)
```

输出到 `annotations.jsonl`，每行 8 个字段（`annotation_id / audit_unit_id / material_id / page_index / value / status / label / bbox`）：

| 字段 | 规则 |
|---|---|
| `annotation_id`、`audit_unit_id`、`material_id`、`page_index` | **原样回传**，不许改写、不许缺 |
| `value` | 只填 target 指定的内容；**要求"完整字段行"时必须含字段名**（`型号：EDU-753`），矩阵格只填"有记录/无记录" |
| `status` | `value`（可读且合法）/ `unreadable`（读不出，**value 必须 null**）/ `invalid_value`（读得出但格式违规，如 `QLAB-75382`） |
| `label` | 这条规则在**该单元全部材料**下的结论，不是这一页的结论 |
| `bbox` | 归一化 `[x1,y1,x2,y2]`，框目标行/对象；不可读时框遮挡区域。IoU 要 ≥ 0.5 |

评分是"7 个字段全对才得 1/42"，所以**宁可少填也不许润色**：`value` 里多一个空格、把半角冒号改成全角、把 `null` 写成 `"null"`，都算错。

---

## 3. facts 契约（照抄即可）

### 3.1 页面级字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `material_id` / `page_index` | str / int≥1 | 原样透传 |
| `declared_role` | str | `materials[].role` 原样 |
| `inferred_kind` | enum | `package / document / product / tag / instructions / unknown` |
| `face_id` | str\|null | **只能取 `material_context[material_id].face_id`**，不要从图上"包装资料/正面"标题推测 |
| `source_type` | enum | `photo / design / render / unknown`（R006 依赖） |
| `is_standard_front_view` | bool\|null | 无法判断给 null（R024/R030 依赖） |
| `width` / `height` | int | 像素尺寸 |
| `lines[]` | array | 整页 OCR 行：`{line_id, text, bbox, score, panel_id, status}` |
| `panels[]` | array | 标签块/文件块/说明块/标记组（见 3.2） |
| `faces[]` | array | `{face_id, bbox, complete}`，R001/R002/R019 依赖 `complete` |
| `occlusions[]` | array | `{occlusion_id, bbox, kind, covers_field}`，kind∈`stripe_sticker/tape/hand/other` |
| `connections[]` | array | `{from_panel, to_kind, bbox}`，to_kind∈`package/product/component/unknown` |
| `marks[]` | array | `{shape, bbox, count, outline_only, inner_text, color}` |
| `grid` | object\|null | `{row_ids, col_ids, cells[{row_id, col_id, state, bbox}]}`，state∈`present/absent/unreadable` |

### 3.2 面板与字段

```text
panel = { panel_id, kind, bbox, voided, region_complete, carrier?, fields[] }
  kind:       label / document / instructions / mark_group / other
  voided:     该块是否带清晰"作废"标记（作用域只到这一块）
  region_complete: 该块在规定范围内是否完整可见（决定"缺失"还是"看不清"）
  carrier:    { type: printed|sticker|tag|unknown, connection_visible: bool|null }

field = { name, raw, value, status, bbox }
  name:   图上印刷的字段名原文（"材料编号"不能写成"编号"）
  raw:    整行原文，含字段名（"材料编号：QLAB-753826"）
  value:  字段值（"QLAB-753826"）；status != value 时必须为 null
  status: value / unreadable / missing / invalid
```

**三条铁律**

1. **不可读 ≠ 缺失 ≠ 违规。** 看不清→`unreadable`（A 判 ambiguous）；整块完整可见但确实没这行→`missing`（A 判 reject）；读出来但格式违规→`invalid`（A 判 reject）。这三者判错一条，规则结论必错。
2. **同名字串不算目标字段。** 页眉"包装资料 / 正面"、右上角"档案 123456"、底部"运输记录 / 批次备注 K90"都是版面装饰，不能当字段；只有面板内"字段名：值"的行才算。
3. **不要猜。** 被斜纹贴/手/胶带盖住的字段，`status="unreadable"` + `occlusions[].covers_field` 指向它；申报值不能拿来补图上的值（官方明令）。

### 3.3 三个可直接抄的例子

**① 包装页（印刷标签，90mm 附签场景）**

```json
{
  "material_id": "m3b1c834ad3bf498cc7d110de18fccfc5", "page_index": 1,
  "declared_role": "package_photos", "inferred_kind": "package",
  "face_id": "front", "source_type": "photo", "is_standard_front_view": true,
  "width": 1440, "height": 1080,
  "lines": [
    {"line_id": "l1", "text": "型号：EDU-753", "bbox": [0.116, 0.182, 0.281, 0.229], "score": 0.98, "panel_id": "p1", "status": "value"},
    {"line_id": "l2", "text": "材料编号：QLAB-753826", "bbox": [0.116, 0.250, 0.376, 0.296], "score": 0.97, "panel_id": "p1", "status": "value"}
  ],
  "panels": [{
    "panel_id": "p1", "kind": "label", "bbox": [0.110, 0.170, 0.390, 0.305],
    "voided": false, "region_complete": true,
    "carrier": {"type": "tag", "connection_visible": true},
    "fields": [
      {"name": "型号", "raw": "型号：EDU-753", "value": "EDU-753", "status": "value", "bbox": [0.116, 0.182, 0.281, 0.229]},
      {"name": "材料编号", "raw": "材料编号：QLAB-753826", "value": "QLAB-753826", "status": "value", "bbox": [0.116, 0.250, 0.376, 0.296]}
    ]
  }],
  "faces": [{"face_id": "front", "bbox": [0.05, 0.13, 0.95, 0.90], "complete": true}],
  "connections": [{"from_panel": "p1", "to_kind": "package", "bbox": [0.300, 0.270, 0.380, 0.285]}],
  "occlusions": [], "marks": [], "grid": null
}
```

- 90mm 时 A 判 `reject`（WRONG_CARRIER），因为 `carrier.type="tag"` 且尺寸 < 100mm 才允许附签——**这个判断完全取决于你把 `carrier` 填对**。

**② 证明文件页**

```json
{
  "material_id": "mfbf380e...", "page_index": 1, "declared_role": "certificate",
  "inferred_kind": "document", "face_id": null, "source_type": "photo",
  "is_standard_front_view": null, "width": 1440, "height": 1080,
  "panels": [{
    "panel_id": "d1", "kind": "document", "bbox": [0.110, 0.170, 0.850, 0.470],
    "voided": false, "region_complete": true,
    "fields": [
      {"name": "材料编号", "raw": "材料编号：QLAB-753826", "value": "QLAB-753826", "status": "value", "bbox": [0.116, 0.182, 0.376, 0.229]},
      {"name": "覆盖型号", "raw": "覆盖型号：EDU-753", "value": "EDU-753", "status": "value", "bbox": [0.116, 0.250, 0.376, 0.296]},
      {"name": "有效起始日", "raw": "有效起始日：2029-01-01", "value": "2029-01-01", "status": "value", "bbox": [0.116, 0.318, 0.400, 0.364]},
      {"name": "有效截止日", "raw": "有效截止日：2029-07-12", "value": "2029-07-12", "status": "value", "bbox": [0.116, 0.385, 0.400, 0.431]}
    ]
  }],
  "lines": [], "faces": [], "occlusions": [], "connections": [], "marks": [], "grid": null
}
```

**③ 组件矩阵页（R050 专用）**

```json
{
  "material_id": "m...", "page_index": 1, "declared_role": "certificate",
  "inferred_kind": "document", "face_id": null, "source_type": "photo",
  "is_standard_front_view": null, "width": 1440, "height": 1080,
  "panels": [{"panel_id": "d1", "kind": "document", "bbox": [0.05, 0.10, 0.95, 0.90], "voided": false, "region_complete": true, "fields": []}],
  "grid": {
    "row_ids": ["T1", "T2", "T3"],
    "col_ids": ["P470", "P438", "P279"],
    "cells": [
      {"row_id": "T1", "col_id": "P470", "state": "absent",     "bbox": [0.17, 0.25, 0.43, 0.44]},
      {"row_id": "T1", "col_id": "P438", "state": "absent",     "bbox": [0.43, 0.25, 0.69, 0.44]},
      {"row_id": "T1", "col_id": "P279", "state": "present",    "bbox": [0.69, 0.25, 0.94, 0.44]},
      {"row_id": "T2", "col_id": "P470", "state": "absent",     "bbox": [0.17, 0.44, 0.43, 0.63]},
      {"row_id": "T2", "col_id": "P438", "state": "present",    "bbox": [0.43, 0.44, 0.69, 0.63]},
      {"row_id": "T2", "col_id": "P279", "state": "absent",     "bbox": [0.69, 0.44, 0.94, 0.63]},
      {"row_id": "T3", "col_id": "P470", "state": "present",    "bbox": [0.17, 0.63, 0.43, 0.82]},
      {"row_id": "T3", "col_id": "P438", "state": "absent",     "bbox": [0.43, 0.63, 0.69, 0.82]},
      {"row_id": "T3", "col_id": "P279", "state": "unreadable", "bbox": [0.69, 0.63, 0.94, 0.82]}
    ]
  },
  "lines": [], "faces": [], "occlusions": [], "connections": [], "marks": []
}
```

- **格子的行列身份必须来自表头 OCR**（行标题 `T1`、列标题 `P470`），不能按"点阵坐标顺序"编号。A 的 R050 是拿 `(row_id, col_id) → 型号` 去和申报清单配对的，顺序打乱照样能判对；但如果你按顺序编号，隐藏集一换行序就全错。

---

## 4. 按这个顺序做（每步都能独立验收）

| 步骤 | 做什么 | 怎么算完成 | 影响哪些规则 |
|---|---|---|---|
| **W1-1** | 解码 + 尺寸 + `inferred_kind` + `faces[]`（完整可见性） | 3 张样例图能输出合法 PageFacts（对着 schema 逐字段核） | R001、R002、R019 |
| **W1-2** | 面板切分 + OCR 行 + 字段解析（`name/raw/value/status`） | 包装页能正确切出"型号/材料编号"两行；不可读时给 `unreadable` 而不是猜 | B001、R007、R013、R021 |
| **W1-3** | `carrier` + `connections[]` | 90mm 附签的案例能判出 `tag` + `connection_visible=true` | **B001@3.1、R022、R057、R060** |
| **W2** | `grid`（行列标题 + 三态） | 矩阵四例（pass/reject/ambiguous/reject）全部对 | **R050 六条** |
| **W2** | `occlusions[]` + 补充视图关联 | 斜纹贴案例能出 `covers_field` + 补图面板 | R005 |
| **W3** | `marks[]`（形状/空心/色/数量/字高） | 圆/三角/三星/色点案例全对 | R024—R030 |
| **W4** | `retry_ocr` 增强复读 | 低质量图重读后 `unreadable` 减少但不误判 | 全局 |

**优先级就是这张表的顺序**，因为它等于"每投入一天能救活多少条规则"。

---

## 5. 怎么自测（不用等 A）

1. **契约自检**：用 `contracts/facts.schema.json` 校验输出（`jsonschema` 或自己写 20 行检查器都行）。`page_index` 必须是 int，`bbox` 必须 0≤x1<x2≤1、0≤y1<y2≤1。
2. **人工对照三张图**：`03_公开开发集/inputs/assets/` 里随便挑 3 个 `sample_id`，把图打开、把 JSON 写出来，逐字段肉眼核。
3. **接 A 的引擎跑真实结论**：`python -c "from o2audit_v2.engine.interpreter import evaluate_unit"`，用你的 facts + 对应 spec 跑，看结论是否符合题意。这是最快的反馈回路（比我写 260 个单测更真实）。
4. **接公开集 20 条 B001**：`python scripts/validate_public.py` 现在是"从 gold 的 visible_facts 造 facts"，改成"调你的 `extract_page_facts`"就是 G2 的验收脚本——这一步做成，A 的 G2 就完成了。

---

## 6. 我需要你回执的 7 个问题

| # | 问题 | 为什么必须你答 |
|---|---|---|
| 1 | `lines[]` 能不能给**整页** OCR 行（不只字段行）？ | R031/R035/R036 判"六字完整""不得只写某句"，需要整行原文；只给字段行会漏 |
| 2 | `status="missing"` 由谁判？ | 要区分"完整可见但没这行"（reject）与"这页没拍到"（ambiguous）；你判 missing 我才敢判 reject |
| 3 | `panel_id` 能否做到"同页唯一、同一标签的字段同 panel"？ | B001 第 2 项、R021 靠它判"同一张标签" |
| 4 | `grid` 什么时候能出？ | R050 六条现在全 ambiguous，是最大一块可回收分数 |
| 5 | `marks[].color` 是否保留 RGB 原图判断（不转灰度）？ | R028 蓝/黄点，灰度图只能给 null→ambiguous |
| 6 | `source_type` 能否区分 `design/render` 与 `photo`？ | R006 就靠这个判 reject |
| 7 | `retry_ocr` 的"重读成功"标准是什么？ | 决定"不可读"的最终口径，也影响 ambiguous 率 |

回执方式：在本文档末尾加一行 `- 2026-xx-xx B：……`，或直接在群里回。**问题 1—4 会阻塞我判 reject 的能力，优先答。**

---

## 7. 红线（违反会被判 invalid，不是扣分）

1. **不读 `03_公开开发集/references/` 或任何 gold 文件**来影响输出（build/infer/annotate 阶段）。
2. **不硬编码**坐标、比例、图片尺寸、样本 ID、规则 ID。
3. **不猜**：看不清就是 `unreadable`，不许用申报值/其他材料补。
4. **不改 A 的目录**：`o2audit_v2/engine/`、`o2audit_v2/rules/`、`tests/specs/` 归 A；你要改契约，先改 `contracts/facts.schema.json` 并同步告诉 A。
5. **输出不许多字段**：官方 schema 是 `additionalProperties: false`，多加一个键整行 invalid。
6. **一页一份 PageFacts**：不要把多页合成一份，也不要把一页拆成多份。

---

## 8. 交接物清单（B 完成时应该有的东西）

```text
o2audit_v2/facts/builder.py          # extract_page_facts 实现
o2audit_v2/facts/cv.py / ocr.py      # 你的实现细节，随便拆
o2audit_v2/annotate/runner.py        # locate_target 实现
tests/facts/test_contract.py         # 至少 3 份手写 PageFacts 的 schema 校验
tests/facts/test_extract_<n>.py      # 真实图 → facts 的快照测试（图会变就跳过，别硬断言像素）
docs/facts.md                        # 字段含义、不可读判据、已知局限
```

A 这边对应的验收动作：把你的 facts 接到 `validate_public.py`，跑公开集 B001 20 条，看 `exact` 从现在的 19/20 变成多少——**这就是 G2 的判据**。
