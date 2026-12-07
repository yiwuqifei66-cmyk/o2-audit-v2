"""F01 / F04 / F05 视觉与版式算子的实现（A 代写，字段依赖待 B 确认）。

这些算子只读 PageFacts 里的版面结构（faces / panels / occlusions / connections /
marks / cut_lines），不读像素。规则原文见 `o2audit_v2/rules/specs/R0xx@3.0.json`
的 `source_quotes`。

注册进 `ops.CHECKS` 的方式：`ops.py` 末尾 `from . import visual_ops`，本模块 import
时把 18 个算子塞进同一张表，编译器与解释器不需要知道它们来自哪个文件。
"""
from __future__ import annotations

from . import ops
from .ops import Res

FIELD_KINDS = {"label", "mark_group", "instructions", "document", "other"}


# ---------------------------------------------------------------- 基础工具


def _pages(ctx: dict) -> list[dict]:
    return [p for p in (ctx.get("pages") or []) if isinstance(p, dict)]


def _is_document(page: dict) -> bool:
    kind = page.get("inferred_kind")
    role = page.get("declared_role") or page.get("role")
    return kind == "document" or role == "document"


def _package_pages(ctx: dict) -> list[dict]:
    return [p for p in _pages(ctx) if not _is_document(p)]


def _panels(page: dict) -> list[dict]:
    return [p for p in (page.get("panels") or []) if p.get("voided") is not True]


def _field(panel: dict, name: str) -> dict | None:
    for item in panel.get("fields") or []:
        if item.get("name") == name:
            return item
    return None


def _readable(item: dict | None) -> bool:
    return bool(item) and item.get("status") == "value" and item.get("value") not in (None, "")


def _ev(page: dict, fact: str) -> dict:
    return {
        "material_id": page.get("material_id"),
        "page_index": page.get("page_index", 1),
        "fact": fact,
    }


def _faces(page: dict) -> list[dict]:
    return [f for f in (page.get("faces") or []) if isinstance(f, dict)]


def _face(page: dict, face_id: str) -> dict | None:
    for face in _faces(page):
        if face.get("face_id") == face_id:
            return face
    if page.get("face_id") == face_id:
        return {"face_id": face_id, "bbox": [0.0, 0.0, 1.0, 1.0], "complete": None}
    return None


def _bbox(item: dict | None) -> list[float] | None:
    if not item:
        return None
    box = item.get("bbox") if isinstance(item, dict) else None
    if isinstance(box, (list, tuple)) and len(box) == 4:
        return [float(x) for x in box]
    return None


def _center(box: list[float]) -> tuple[float, float]:
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def _overlap(a: list[float], b: list[float]) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def _segment_hits_rect(seg: list[float], box: list[float]) -> bool:
    """线段与矩形是否相交（Liang–Barsky 裁剪）。"""
    x1, y1, x2, y2 = seg
    dx, dy = x2 - x1, y2 - y1
    t0, t1 = 0.0, 1.0
    for p, q in (
        (-dx, x1 - box[0]),
        (dx, box[2] - x1),
        (-dy, y1 - box[1]),
        (dy, box[3] - y1),
    ):
        if p == 0:
            if q < 0:
                return False
        else:
            r = q / p
            if p < 0:
                t0 = max(t0, r)
            else:
                t1 = min(t1, r)
            if t0 > t1:
                return False
    return True


def _marks(page: dict) -> list[dict]:
    return [m for m in (page.get("marks") or []) if isinstance(m, dict)]


def _mark_center(mark: dict) -> tuple[float, float] | None:
    box = _bbox(mark)
    return _center(box) if box else None


def _scenario(ctx: dict, key: str) -> object:
    return (ctx.get("declared") or {}).get("scenario", {}).get(key) if isinstance((ctx.get("declared") or {}).get("scenario"), dict) else None


def _first_package_page(ctx: dict, face_id: str | None = None) -> dict | None:
    for page in _package_pages(ctx):
        if face_id is None or page.get("face_id") == face_id:
            return page
    return None


def _front_page(ctx: dict) -> dict | None:
    page = _first_package_page(ctx, "front")
    if page is not None:
        return page
    for candidate in _package_pages(ctx):
        if any(face.get("face_id") == "front" for face in _faces(candidate)):
            return candidate
    return None


# ---------------------------------------------------------------- F01 实拍证据完整性


def chk_face_bounds(params: dict, ctx: dict) -> Res:
    """R001：主面四边界必须在一张实拍图里完整可见。"""
    front = _front_page(ctx)
    if front is None:
        return Res(False, "MAIN_FACE_MISSING", "未提交外包装主面视图。")
    face = _face(front, "front")
    if face is None:
        return Res(None, "FACE_BOUNDARY_UNKNOWN", "无法确认图中哪一面是主面。")
    box = _bbox(face) or [0.0, 0.0, 1.0, 1.0]
    if face.get("complete") is False:
        return Res(False, "FACE_BOUNDARY_CROPPED", "主面被裁切，四边界不完整。")
    for occl in front.get("occlusions") or []:
        obox = _bbox(occl)
        if obox and _overlap(obox, box) and _touch_border(obox, box):
            return Res(None, "FACE_BOUNDARY_OCCLUDED", "主面边界被遮挡，无法确认完整四边。")
    if face.get("complete") is None:
        return Res(None, "FACE_BOUNDARY_UNKNOWN", "主面是否完整未给出可核对结论。")
    return Res(True, "", "主面四边界完整可见。")


def _touch_border(inner: list[float], outer: list[float], tol: float = 0.01) -> bool:
    return (
        inner[0] <= outer[0] + tol
        or inner[1] <= outer[1] + tol
        or inner[2] >= outer[2] - tol
        or inner[3] >= outer[3] - tol
    )


def chk_required_faces(params: dict, ctx: dict) -> Res:
    """R002：required_faces 的每一面都要有实拍。"""
    required = (ctx.get("declared") or {}).get("required_faces")
    if not isinstance(required, list) or not required:
        return Res(None, "REQUIRED_FACES_UNKNOWN", "未提供需提交的检查面清单。")
    present: set[str] = set()
    for page in _package_pages(ctx):
        if page.get("face_id"):
            present.add(str(page["face_id"]))
        for face in _faces(page):
            if face.get("face_id"):
                present.add(str(face["face_id"]))
    missing = [f for f in required if str(f) not in present]
    if missing:
        return Res(False, "FACE_MISSING", f"缺少检查面：{'、'.join(map(str, missing))}。")
    return Res(True, "", "申报的检查面均有实拍。")


def chk_doc_page_count(params: dict, ctx: dict) -> Res:
    """R003：证明文件须提交第 1—N 页。"""
    expected = (ctx.get("declared") or {}).get("expected_page_count")
    pages = [p for p in _pages(ctx) if _is_document(p)]
    if expected is None:
        return Res(None, "PAGE_COUNT_UNKNOWN", "未提供证明文件总页数，无法核对是否缺页。")
    if not pages:
        return Res(False, "PAGE_MISSING", "未提交证明文件页面。")
    if len(pages) < int(expected):
        return Res(False, "PAGE_MISSING", f"证明文件共 {expected} 页，仅提交 {len(pages)} 页。")
    for page in pages:
        for line in page.get("lines") or []:
            text = str(line.get("text") or "")
            if "{MASK}" in text and "页" in text:
                return Res(None, "PAGE_NUMBER_UNREADABLE", "页码不可读，无法核对完整性。")
    return Res(True, "", f"证明文件 {expected} 页齐全。")


def chk_tag_connection(params: dict, ctx: dict) -> Res:
    """R004：附签必须显示与载体/商品的连接关系。"""
    tags = [
        (page, panel)
        for page in _package_pages(ctx)
        for panel in _panels(page)
        if (panel.get("carrier") or {}).get("type") == "tag"
    ]
    if not tags:
        return Res(True, "", "未使用附签，规则不额外约束。")
    for page, panel in tags:
        if not any(item.get("name") for item in panel.get("fields") or []):
            continue
        visible = (panel.get("carrier") or {}).get("connection_visible")
        if visible is False:
            return Res(False, "TAG_NOT_CONNECTED", "附签未显示连接件，无法确认与包装相连。")
        if visible is None:
            return Res(None, "TAG_CONNECTION_UNKNOWN", "附签连接关系不可确认。")
        return Res(True, "", "附签、连接件与载体同图可见。")
    return Res(True, "", "附签未承载字段，规则不额外约束。")


def chk_occlusion_supplement(params: dict, ctx: dict) -> Res:
    """R005：被遮挡的待核验字段须有不遮挡的补充视图。"""
    target = (ctx.get("declared") or {}).get("target_field") or params.get("field")
    if not target:
        return Res(None, "TARGET_FIELD_UNKNOWN", "未提供待核验字段名。")
    obscured = []
    readable = []
    for page in _package_pages(ctx):
        occlusions = [o for o in page.get('occlusions') or [] if _bbox(o)]
        for panel in _panels(page):
            item = _field(panel, target)
            if not item:
                continue
            box = _bbox(item)
            covered = any(o.get('covers_field') == target or (box and _overlap(_bbox(o), box))
                          for o in occlusions)
            if _readable(item) and not covered:
                readable.append(page)
            elif covered:
                obscured.append(page)
    if not obscured and readable:
        return Res(True, '', f'{target} 在无遮挡视图中可见。')
    if obscured and not readable:
        return Res(False, 'OCCLUDED_NO_SUPPLEMENT', f'{target} 被遮挡且未提供同字段补充视图。')

    def anchors(page):
        return {name: item for panel in _panels(page)
                for name in ('材料编号', '型号', '主型号') if name != target
                if (item := _field(panel, name)) is not None}

    for original in obscured:
        matched = False
        conflict = False
        for supplement in readable:
            left, right = anchors(original), anchors(supplement)
            shared = set(left) & set(right)
            unknown = False
            equal = False
            mismatch = False
            for name in shared:
                if not _readable(left[name]) or not _readable(right[name]):
                    unknown = True
                    continue
                normalize = ops.normalize_number if name == '材料编号' else ops.normalize_model_key
                if normalize(str(left[name]['value'])) != normalize(str(right[name]['value'])):
                    mismatch = True
                else:
                    equal = True
            conflict = conflict or mismatch
            # Pages of the same supplied material already have an explicit association.
            same_material = original.get('material_id') and original.get('material_id') == supplement.get('material_id')
            if not mismatch and not unknown and (equal or (not shared and same_material)):
                matched = True
                break
        if not matched:
            if conflict:
                return Res(False, 'SUPPLEMENT_ANCHOR_MISMATCH', '补充视图与主图的业务锚点冲突。')
            return Res(None, 'SUPPLEMENT_ANCHOR_UNKNOWN', '业务锚点不可读或缺失，无法关联补充视图。')
    if obscured:
        return Res(True, '', f'{target} 的补充视图可读且关联成立。')
    return Res(None, 'OCCLUSION_UNKNOWN', f'{target} 的遮挡情况不可判读。')


def chk_photo_only(params: dict, ctx: dict) -> Res:
    """R006：批次号/序列号只能由实拍图作证。"""
    field = params.get("field") or "批次号"
    sources: list[str] = []
    for page in _package_pages(ctx):
        for panel in _panels(page):
            if _field(panel, field):
                sources.append(str(page.get("source_type") or "unknown"))
    if not sources:
        return Res(False, "FIELD_MISSING", f"未找到{field}。")
    if all(s in {"design", "render"} for s in sources):
        return Res(False, "SOURCE_NOT_PHOTO", f"{field} 仅出现在设计稿/渲染图中，不能作为实拍证据。")
    if any(s == "unknown" for s in sources):
        return Res(None, "SOURCE_UNKNOWN", f"{field} 的来源无法确认是否为实拍。")
    return Res(True, "", f"{field} 由实拍图作证。")


# ---------------------------------------------------------------- F04 标签位置与载体


def chk_label_on_face(params: dict, ctx: dict) -> Res:
    """R019：主型号标签须在指定包装正面。"""
    field = params.get("field") or "型号"
    front_pages = [p for p in _package_pages(ctx) if p.get("face_id") == "front"]
    for page in _package_pages(ctx):
        for panel in _panels(page):
            if not _field(panel, field):
                continue
            if page.get("face_id") == "front":
                return Res(True, "", f"{field} 标签位于包装正面。")
            return Res(False, "LABEL_NOT_ON_FRONT", f"{field} 标签不在包装正面。")
    if not front_pages:
        return Res(None, "FRONT_VIEW_MISSING", "未提交正面视图，无法核对标签位置。")
    return Res(False, "FIELD_MISSING", f"未找到{field}字段。")


def chk_serial_on_product(params: dict, ctx: dict) -> Res:
    """R020：序列号须直接标记/固定在商品本体。"""
    field = params.get("field") or "序列号"
    found = False
    for page in _package_pages(ctx):
        for panel in _panels(page):
            if not _field(panel, field):
                continue
            found = True
            if page.get("face_id") == "product" or panel.get("kind") == "mark_group":
                return Res(True, "", "序列号位于商品本体。")
    if found:
        return Res(False, "SERIAL_NOT_ON_PRODUCT", "序列号只出现在外包装或说明纸上。")
    return Res(None, "SERIAL_UNKNOWN", "未能确认序列号的载体。")


def chk_same_label(params: dict, ctx: dict) -> Res:
    """R021：型号与材料编号须在同一张可辨认边界的标签上。"""
    fields = params.get("fields") or ["型号", "材料编号"]
    located: dict[str, list[tuple[dict, dict]]] = {name: [] for name in fields}
    for page in _package_pages(ctx):
        for panel in _panels(page):
            for name in fields:
                item = _field(panel, name)
                if item:
                    located[name].append((panel, item))
    for name in fields:
        if not located[name]:
            if any(panel.get('region_complete') is False
                   for page in _package_pages(ctx) for panel in _panels(page)):
                return Res(None, 'LABEL_BOUNDARY_UNKNOWN', '标签区域受遮挡，无法确认字段及边界。')
            return Res(False, "FIELD_MISSING", f"未找到{name}字段。")
    panels = [
        id(panel)
        for name in fields
        for panel, _ in located[name]
    ]
    if len(set(panels)) > 1:
        return Res(False, "FIELDS_DIFFERENT_LABELS", "型号与材料编号不在同一张标签上。")
    panel = located[fields[0]][0][0]
    if not panel.get("region_complete"):
        return Res(None, "LABEL_BOUNDARY_UNKNOWN", "标签边界不完整，无法确认是同一张标签。")
    return Res(True, "", "型号与材料编号位于同一张标签。")


def chk_cut_avoid(params: dict, ctx: dict) -> Res:
    """R023：开封切线不得穿过型号/材料编号字段。"""
    fields = params.get("fields") or ["型号", "材料编号"]
    cuts = (ctx.get("declared") or {}).get("opening_cut_lines") or []
    if not cuts:
        return Res(True, "", "未标出开封切线，不做额外约束。")
    checked = False
    for page in _package_pages(ctx):
        material = page.get("material_id")
        segments = [
            [float(c["x1"]), float(c["y1"]), float(c["x2"]), float(c["y2"])]
            for c in cuts
            if isinstance(c, dict) and c.get("material_id") in (None, material)
        ]
        if not segments:
            continue
        for panel in _panels(page):
            for name in fields:
                item = _field(panel, name)
                if not item:
                    continue
                box = _bbox(item)
                if box is None:
                    return Res(None, "FIELD_BOX_UNKNOWN", f"{name} 的位置不可确认，无法核对切线。")
                checked = True
                for seg in segments:
                    if _segment_hits_rect(seg, box):
                        return Res(False, "CUT_THROUGH_FIELD", f"开封切线穿过{name}字段。")
    if not checked:
        return Res(None, "FIELDS_NOT_LOCATABLE", "未定位到型号或材料编号字段。")
    return Res(True, "", "开封切线未穿过型号与材料编号。")


# ---------------------------------------------------------------- F05 图形与视觉关系


def chk_mark_upper_half(params: dict, ctx: dict) -> Res:
    """R024：练习标志中心点须位于展示面上半区（正好中线允许）。"""
    page = _front_page(ctx)
    if page is None:
        return Res(None, "VIEW_NOT_STANDARD", "未提交标准正视图，无法判断标志位置。")
    if page.get("is_standard_front_view") is False:
        return Res(None, "VIEW_NOT_STANDARD", "非标准正视图不足以判断标志比例位置。")
    face = _face(page, "front")
    box = _bbox(face)
    if box is None:
        return Res(None, "FACE_BOX_UNKNOWN", "展示面范围不可确认。")
    mid = (box[1] + box[3]) / 2
    for mark in _marks(page):
        center = _mark_center(mark)
        if center is None:
            continue
        if center[1] <= mid:
            return Res(True, "", "练习标志中心位于展示面上半区。")
        return Res(False, "MARK_NOT_ABOVE_MID", "练习标志中心位于展示面下半区。")
    return Res(None, "MARK_MISSING", "未识别到练习标志。")


def chk_circle_mark(params: dict, ctx: dict) -> Res:
    """R025：圆标须是闭合空心圆，圆内无文字。"""
    circles = [m for m in _all_marks(ctx) if m.get("shape") == "circle"]
    if not circles:
        return Res(False, "CIRCLE_MISSING", "未找到圆标。")
    for mark in circles:
        if mark.get("inner_text"):
            continue
        if mark.get("outline_only") is True:
            return Res(True, "", "圆标为闭合空心圆且圆内无文字。")
        if mark.get("outline_only") is False:
            return Res(False, "CIRCLE_NOT_OUTLINE", "圆标为实心圆，不是空心圆标。")
    return Res(None, "CIRCLE_UNREADABLE", "圆标是否空心/是否含文字不可确认。")


def chk_triangle_dot(params: dict, ctx: dict) -> Res:
    """R026：三角点标 = 闭合三角边框 + 框内一个实心点。"""
    marks = _all_marks(ctx)
    triangles = [m for m in marks if m.get("shape") == "triangle"]
    dots = [m for m in marks if m.get("shape") == "dot"]
    if not triangles:
        return Res(False, "TRIANGLE_MISSING", "未找到三角边框。")
    triangle = triangles[0]
    tbox = _bbox(triangle)
    if tbox is None:
        return Res(None, "TRIANGLE_UNREADABLE", "三角边框范围不可确认。")
    inside = [d for d in dots if (_bbox(d) and _center(_bbox(d)) and tbox[0] <= _center(_bbox(d))[0] <= tbox[2] and tbox[1] <= _center(_bbox(d))[1] <= tbox[3])]
    if len(inside) == 1:
        return Res(True, "", "三角边框内恰有一个实心点。")
    if not inside:
        return Res(False, "TRIANGLE_DOT_MISSING", "三角边框内没有实心点。")
    return Res(False, "TRIANGLE_DOT_MULTIPLE", "三角边框内有多个点。")


def chk_circle_left_of_square(params: dict, ctx: dict) -> Res:
    """R027：圆标与方标同时存在，圆标中心在方标中心左侧。"""
    marks = _all_marks(ctx)
    circle = next((m for m in marks if m.get("shape") == "circle" and _bbox(m)), None)
    square = next((m for m in marks if m.get("shape") == "square" and _bbox(m)), None)
    if circle is None or square is None:
        return Res(False, "MARK_MISSING", "圆标或方标缺失。")
    cx, _ = _center(_bbox(circle))
    sx, _ = _center(_bbox(square))
    if cx < sx:
        return Res(True, "", "圆标位于方标左侧。")
    return Res(False, "CIRCLE_NOT_LEFT", "圆标不在方标左侧。")


def chk_colored_dot(params: dict, ctx: dict) -> Res:
    """R028：蓝版含蓝色圆点、黄版含黄色圆点。"""
    version = str((ctx.get("declared") or {}).get("declared_color_version") or "")
    expected = {"蓝版": "blue", "黄版": "yellow"}.get(version)
    if expected is None:
        return Res(None, "COLOR_VERSION_UNKNOWN", "未提供颜色版本，无法核对标识颜色。")
    dots = [m for m in _all_marks(ctx) if m.get("shape") in {"dot", "circle"}]
    if not dots:
        return Res(False, "DOT_MISSING", "未找到圆点。")
    colors = [m.get("color") for m in dots]
    if any(c is None for c in colors):
        return Res(None, "COLOR_UNKNOWN", "黑白或不可辨色，无法判断标识颜色。")
    if expected in colors:
        return Res(True, "", f"标识区含{version}对应的圆点。")
    return Res(False, "COLOR_MISMATCH", f"标识区圆点颜色与{version}不符。")


def chk_three_stars(params: dict, ctx: dict) -> Res:
    """R029：包装正面须恰好三个未作废实心星形标志。"""
    page = _front_page(ctx)
    if page is None:
        return Res(None, "FRONT_VIEW_MISSING", "未提交包装正面视图。")
    stars = [m for m in _marks(page) if m.get("shape") == "star" and m.get("voided") is not True]
    solid = [m for m in stars if m.get("outline_only") is not True]
    if len(solid) == 3:
        return Res(True, "", "正面恰有三个实心星形标志。")
    if len(solid) != 3:
        return Res(False, "STAR_COUNT_MISMATCH", f"正面实心星形标志为 {len(solid)} 个，不是三个。")
    return Res(None, "STAR_UNREADABLE", "星形标志数量不可确认。")


def chk_mark_vs_text_height(params: dict, ctx: dict) -> Res:
    """R030：练习标志高度 ≥ 同组型号文字字符高度的 1.5 倍。"""
    ratio = float(params.get("ratio") or 1.5)
    page = _front_page(ctx)
    if page is None or page.get("is_standard_front_view") is False:
        return Res(None, "VIEW_NOT_STANDARD", "非标准正视图无法测量比例。")
    marks = [m for m in _marks(page) if _bbox(m)]
    model = None
    for panel in _panels(page):
        model = model or _field(panel, "型号")
    if not marks or model is None or _bbox(model) is None:
        return Res(None, "MEASURE_UNAVAILABLE", "标志或型号文字的位置不可测量。")
    mark_box = _bbox(marks[0])
    text_box = _bbox(model)
    mark_h = mark_box[3] - mark_box[1]
    text_h = text_box[3] - text_box[1]
    if text_h <= 0:
        return Res(None, "MEASURE_UNAVAILABLE", "型号文字高度为 0，无法比较。")
    if mark_h >= ratio * text_h:
        return Res(True, "", f"标志高度为文字的 {mark_h / text_h:.2f} 倍，满足 {ratio} 倍要求。")
    return Res(False, "MARK_TOO_SMALL", f"标志高度仅为文字的 {mark_h / text_h:.2f} 倍。")


def _all_marks(ctx: dict) -> list[dict]:
    out = []
    for page in _package_pages(ctx):
        out.extend(_marks(page))
    return out


CHECKS = {
    "face_bounds": chk_face_bounds,
    "required_faces": chk_required_faces,
    "doc_page_count": chk_doc_page_count,
    "tag_connection": chk_tag_connection,
    "occlusion_supplement": chk_occlusion_supplement,
    "photo_only": chk_photo_only,
    "label_on_face": chk_label_on_face,
    "serial_on_product": chk_serial_on_product,
    "same_label": chk_same_label,
    "cut_avoid": chk_cut_avoid,
    "mark_upper_half": chk_mark_upper_half,
    "circle_mark": chk_circle_mark,
    "triangle_dot": chk_triangle_dot,
    "circle_left_of_square": chk_circle_left_of_square,
    "colored_dot": chk_colored_dot,
    "three_stars": chk_three_stars,
    "mark_vs_text_height": chk_mark_vs_text_height,
}

ops.CHECKS.update(CHECKS)
