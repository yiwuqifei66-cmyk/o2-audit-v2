# B（视觉与事实）抽取层说明

> Owner: Role B　配套：[`contracts/facts.schema.json`](../../contracts/facts.schema.json)、[A-B-C 接口对齐](../alignment/A-B-C-接口对齐.md)
> 一句话：把“一页图片”变成一份**看得见的事实**（PageFacts），绝不替 A 下结论。

## 1. 模块地图

| 文件 | 职责 |
|---|---|
| `o2audit_v2/extract/loader.py` | PNG/JPEG 解码、PDF 指定页光栅化（统一 RGB uint8） |
| `o2audit_v2/extract/ocr.py` | RapidOCR 整页行识别 + `retry_ocr` 对比度增强复读 |
| `o2audit_v2/extract/geometry.py` | 面板框、遮挡、附签连接、几何颜色标志检测 |
| `o2audit_v2/extract/matrix.py` | R050 组件×型号二维矩阵（行列身份来自表头 OCR） |
| `o2audit_v2/facts/schema.py` | PageFacts 轻量校验器（不依赖 jsonschema） |
| `o2audit_v2/facts/builder.py` | `extract_page_facts`：把上面各层组装成 PageFacts |
| `o2audit_v2/annotate/runner.py` | `locate_target`：按标注指令定位文本行/矩阵格 |

所有 OpenCV / RapidOCR / pypdfium2 依赖都是**惰性导入**：缺失时降级（OCR 空、几何单面板、
矩阵 None），不把单据炸成 `error`。

## 2. 字段语义（facts 与标注的三处关键区分）

1. **不可读 ≠ 缺失 ≠ 违规**
   - 看不清 → 字段 `status="unreadable"`（A 判 ambiguous）
   - 区域完整可见但确无该行 → 规则侧据 `region_complete` 判 `missing`（A 判 reject）
   - 读得出但格式违规 → 标注器给 `invalid_value`（A 判 reject）
2. **`value` 不做归一化**：保留空格、连字符、前导零、O/0 区分；归一化是 A 侧算子的职责。
3. **`face_id` 只取 metadata.material_context**：图上“包装资料/正面”是版面标注，不是审核依据。

## 3. 不可读判据（unreadable 口径）

- OCR 行置信度 `< 0.5` → 行与字段判 `unreadable`，`value=null`；
- 遮挡（`occlusions[]`）与字段 bbox 交叠 > 0.5 → 字段判 `unreadable` 并回填 `covers_field`；
- 黑白照片（三通道全等）→ `marks[].color=null`（区分“无色”与“不可辨色”，R028）；
- 表头读不出 → `grid=None`（不按点阵顺序编造行列身份，R050）。

## 4. 已知局限

- **carrier**：只区分“印在主体上（printed）”与“分离块 + 可见连接线（tag）”，
  其余一律 `unknown`（宁 ambiguous 不猜），暂不区分 sticker/printed 的纹理差异。
- **occlusions**：当前只粗判斜纹纸贴（`stripe_sticker`），`tape`/`hand` 未实现。
- **marks**：轮廓近似判形 + 颜色取样判色，光照/遮挡下可能漏检或误判 `outline_only`。
- **matrix**：依赖 Hough 直线聚类成格 + 表头 OCR 绑定，斜置/畸变表格可能检测失败返回 `None`。
- **字段名**：只解析 `_FIELD_NAMES` 词典内的“名：值”行；未知字段名不会成为 field（但仍保留在 `lines[]`）。

## 5. 回执（对应 B-任务清单 §6）

1. `lines[]` 给整页 OCR 行（不只字段行），每行带 bbox/score，`panel_id` 按包含关系归属。
2. `status=missing` 由 A 侧据 `region_complete` 判定；本层不产出 `missing` 字段。
3. `panel_id` 按“框坐标排序”编号，同一张图重跑稳定（无随机 id）。
4. `grid` 只在检出“矩阵 + 表头可读”时产出，否则 `None`。
5. `marks[].color` 在 RGB 上判断；灰度图给 `null`。
6. `source_type` 只透传 `material_context.source_type`，不自行判断 photo/design。
7. `retry_ocr` 的重读成功标准：对比度增强复读后，原低置信行被“同位置”高置信行替换。
