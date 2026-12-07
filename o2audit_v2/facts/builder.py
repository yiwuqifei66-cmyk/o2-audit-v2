"""[Owner: Role B] 把底层 OCR 与几何检测组装为符合 contracts/facts.schema.json 的 PageFacts。

职责边界（严格按 A-B-C 接口对齐 v3）：

- ``material_id`` / ``page_index`` / ``declared_role`` **原样透传**，不改写；
- ``face_id`` **只取** ``material_context[material_id].face_id``，不从图上“包装资料/正面”标题推测；
- ``inferred_kind`` 是 B 对内容的判断，判断不了填 ``unknown``，不猜 ``package``；
- 字段 ``name`` 用图上印刷原文（``材料编号`` 不写 ``编号``），``value`` 原样保留（不归一化）；
- 看不清给 ``unreadable``、读得出但格式违规给 ``invalid``（本组装器只产出 ``value``/``unreadable``，
  ``missing``/``invalid`` 留给规则侧与标注器按目标判断，避免替 A 下结论）。

签名已冻结，C 按它调用：

.. code-block:: python

    extract_page_facts(material, material_context, data_root, *, retry_ocr=False) -> dict
"""

from __future__ import annotations

from pathlib import Path

from o2audit_v2.extract import geometry, loader, matrix, ocr
from o2audit_v2.facts.schema import validate_page_facts

#: 规则侧算子按名查询的字段（与 contracts 示例、engine/ops 的 _find_field 保持一致）。
#: 这是“字段名”词典，不是规则 ID / 坐标，不属于红线禁止的硬编码。
_FIELD_NAMES = (
    "材料编号", "覆盖型号", "有效起始日", "有效截止日", "主型号", "兼容型号",
    "型号", "批次号", "标称重量", "净重", "总重", "序列号", "组件型号",
    "容量", "规格", "生产日期", "产品名称", "Product Name", "件数",
    "支持地址", "启用日", "截止日", "填充物", "可调高度", "签发日",
    "版本", "联系方名称", "起始批次", "结束批次", "批次范围", "替代关系",
    "状态", "标记", "作废",
)


def _infer_kind(role: str) -> str:
    """由 material.role 推断内容类型；判断不了返回 unknown。"""
    r = (role or "").lower()
    if any(key in r for key in ("cert", "document", "证明", "证书", "文件")):
        return "document"
    if any(key in r for key in ("package", "包装", "外包装")):
        return "package"
    if any(key in r for key in ("instruction", "说明", "manual", "指南")):
        return "instructions"
    if any(key in r for key in ("product", "商品", "本体")):
        return "product"
    if any(key in r for key in ("tag", "附签")):
        return "tag"
    return "unknown"


def _resolve(data_root: Path, relative_path: str) -> Path:
    """把 relative_path 解析到 data_root 下，并挡住越界路径。"""
    root = Path(data_root)
    rel = Path(relative_path or "")
    if rel.is_absolute() or any(part in ("..", "") for part in rel.parts):
        raise ValueError(f"非法相对路径：{relative_path!r}")
    return root / rel


def _split_field(text: str) -> tuple[str, str] | None:
    """把 ``型号：EDU-753`` 拆成 (字段名, 值)；不匹配字段名词典返回 None。

    ``型号：``（字段名后无值，如值被遮挡/打码）也返回 (字段名, "")，表示“字段在但
    值不可读”，由调用方转成 ``unreadable``，而不是当成字段缺失。
    """
    for separator in ("：", ":"):
        index = text.find(separator)
        if index <= 0:
            continue
        name = text[:index].strip()
        value = text[index + len(separator):].strip()
        if name in _FIELD_NAMES:
            return name, value
    return None


def _touches_border(box: list[float], tol: float = 0.005) -> bool:
    return box[0] <= tol or box[1] <= tol or box[2] >= 1.0 - tol or box[3] >= 1.0 - tol


def _merge_line_fragments(lines: list[dict]) -> list[dict]:
    """Join adjacent baseline fragments without crossing panels or field labels."""
    merged: list[dict] = []
    for line in sorted(lines, key=lambda item: (item['bbox'][0], item['bbox'][1])):
        box = line['bbox']
        candidates = []
        for previous in merged:
            left = previous['bbox']
            height = max(left[3] - left[1], box[3] - box[1])
            gap = box[0] - left[2]
            if (previous.get('panel_id') == line.get('panel_id')
                    and previous.get('status') == line.get('status')
                    and -0.01 <= gap <= min(0.08, height * 1.5)
                    and abs(box[1] + box[3] - left[1] - left[3]) <= 1.1 * height
                    and _split_field(line.get('text', '')) is None):
                candidates.append((abs(gap), previous))
        if not candidates:
            merged.append(dict(line))
            continue
        previous = min(candidates, key=lambda entry: entry[0])[1]
        left = previous['bbox']
        previous['text'] = previous['text'].rstrip() + ' ' + line['text'].lstrip()
        previous['bbox'] = [min(left[0], box[0]), min(left[1], box[1]),
                            max(left[2], box[2]), max(left[3], box[3])]
        previous['score'] = min(previous.get('score', 1), line.get('score', 1))
    return sorted(merged, key=lambda item: (item['bbox'][1], item['bbox'][0]))


def _overlap(a: list[float], b: list[float]) -> float:
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = w * h
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    return inter / area_a if area_a > 0 else 0.0


def _assign_lines_to_panels(lines: list[dict], panels: list[dict]) -> None:
    """把每条 OCR 行归属到包含它的最内层面板（同页字段必须同 panel_id）。"""
    for line in lines:
        line.setdefault("panel_id", None)
        box = line.get("bbox")
        if not box:
            continue
        candidates = []
        for panel in panels:
            pbox = panel["bbox"]
            ratio = _overlap(box, pbox)
            if ratio >= 0.5:
                p_area = max(0.0, pbox[2] - pbox[0]) * max(0.0, pbox[3] - pbox[1])
                candidates.append((-ratio, p_area, panel))
        if candidates:
            candidates.sort(key=lambda item: (item[0], item[1]))
            line["panel_id"] = candidates[0][2]["panel_id"]


def _mark_voided(panels: list[dict], lines: list[dict]) -> None:
    """面板内出现清晰“作废”字样 -> voided=True（作用域只到这一块）。"""
    for panel in panels:
        for line in lines:
            if line.get("panel_id") == panel["panel_id"] and "作废" in (line.get("text") or ""):
                panel["voided"] = True
                break


def _parse_fields(panels: list[dict], lines: list[dict]) -> None:
    """把面板内的字段行解析成 fields（name/raw/value/status/bbox）。"""
    for panel in panels:
        panel["fields"] = []
        for line in lines:
            if line.get("panel_id") != panel["panel_id"]:
                continue
            text = line.get("text") or ""
            if line.get("status") == "unreadable":
                # 整行不可读：只留字段名线索（若还能从行里认出名），值置空。
                name = None
                for separator in ("：", ":"):
                    idx = text.find(separator)
                    if idx > 0 and text[:idx].strip() in _FIELD_NAMES:
                        name = text[:idx].strip()
                        break
                if name:
                    panel["fields"].append(
                        {"name": name, "raw": text, "value": None, "status": "unreadable", "bbox": line.get("bbox")}
                    )
                continue
            split = _split_field(text)
            if split is None:
                continue
            name, value = split
            if value:
                panel["fields"].append(
                    {"name": name, "raw": text, "value": value, "status": "value", "bbox": line.get("bbox")}
                )
            else:
                # 字段名在、值被遮挡/打码 => unreadable，不是 missing
                panel["fields"].append(
                    {"name": name, "raw": text, "value": None, "status": "unreadable", "bbox": line.get("bbox")}
                )


def _apply_occlusions(panels: list[dict], occlusions: list[dict]) -> None:
    """遮挡压住字段 -> 该字段 unreadable，并回填 occlusions[].covers_field。"""
    for occlusion in occlusions:
        for panel in panels:
            for field in panel["fields"]:
                box = field.get('bbox')
                if not box:
                    continue
                cover = occlusion['bbox']
                height = box[3] - box[1]
                adjacent = (field.get('status') == 'unreadable'
                            and -0.01 <= cover[0] - box[2] <= min(0.08, height * 2)
                            and min(cover[3], box[3]) - max(cover[1], box[1]) >= height * 0.4)
                if adjacent or _overlap(box, cover) > 0.2:
                    field["status"] = "unreadable"
                    field["value"] = None
                    if occlusion.get("covers_field") is None:
                        occlusion["covers_field"] = field["name"]


def _build_faces(face_id, panels: list[dict]) -> list[dict]:
    """face_id 只来自 material_context；给出展示面 bbox 与完整可见性。"""
    if not isinstance(face_id, str) or not face_id:
        return []
    if panels:
        box = [
            min(p["bbox"][0] for p in panels),
            min(p["bbox"][1] for p in panels),
            max(p["bbox"][2] for p in panels),
            max(p["bbox"][3] for p in panels),
        ]
    else:
        box = [0.02, 0.02, 0.98, 0.98]
    return [{"face_id": face_id, "bbox": box, "complete": not _touches_border(box)}]


def extract_page_facts(
    material: dict,
    material_context: dict,
    data_root: Path,
    *,
    retry_ocr: bool = False,
) -> dict:
    """提取单页客观事实（剥离页眉随机档案号噪声，绑定当前任务 material_id）。"""
    material_id = str(material.get("material_id") or "")
    page_index = int(material.get("page_index") or 1)
    role = str(material.get("role") or "")
    media_type = str(material.get("media_type") or "")

    path = _resolve(data_root, str(material.get("relative_path") or ""))
    image = loader.decode_material_page(path, media_type, page_index)
    height, width = image.shape[:2]

    kind = _infer_kind(role)
    context = material_context if isinstance(material_context, dict) else {}
    face_id = context.get("face_id") if isinstance(context.get("face_id"), str) else None
    source_type = context.get("source_type")
    if source_type not in ("photo", "design", "render", "unknown"):
        source_type = "unknown"
    is_std = context.get("is_standard_front_view")
    if not isinstance(is_std, bool):
        is_std = None

    lines = ocr.extract_ocr_lines(image, retry_ocr=retry_ocr)
    kind_hint = "document" if kind == "document" else "label"
    geo = geometry.detect_visual_geometry(image, lines, kind_hint=kind_hint)
    panels = geo["panels"]
    occlusions = geo["occlusions"]
    connections = geo["connections"]
    marks = geo["marks"]

    _assign_lines_to_panels(lines, panels)
    lines = _merge_line_fragments(lines)
    _mark_voided(panels, lines)
    _parse_fields(panels, lines)
    _apply_occlusions(panels, occlusions)

    faces = _build_faces(face_id, panels)
    grid = matrix.detect_component_matrix(image, lines, panels)

    facts = {
        "material_id": material_id,
        "page_index": page_index,
        "declared_role": role,
        "inferred_kind": kind,
        "face_id": face_id,
        "source_type": source_type,
        "is_standard_front_view": is_std,
        "width": int(width),
        "height": int(height),
        "lines": lines,
        "panels": panels,
        "faces": faces,
        "occlusions": occlusions,
        "connections": connections,
        "marks": marks,
        "grid": grid,
    }

    errors = validate_page_facts(facts)
    if errors:
        raise RuntimeError(f"PageFacts 契约校验失败（{material_id}#{page_index}）：" + "；".join(errors))
    return facts
