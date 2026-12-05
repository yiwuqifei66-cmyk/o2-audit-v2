"""[Owner: Role A] 对照组回归集：同一组内只允许一个维度不同。

评分口径（``02_协议与评分/验收项目与评分细则.md``）：
基础质量 = ``16 × B001 两版本 Q 均值 + 4 × 基础对照全对率``；
进阶质量 = ``16 × 60 条 Q 均值 + 4 × 逐规则对照全对率均值``。
一个对照组只有**全部成员**的 label 与 applicability 都正确才算通过；
每组至少 2 个不同单元（``quality.contrasts`` 按 rule_id 分桶取均值）。

这里覆盖角色 A 负责的 44 条规则，每组 2—4 个单元：
适用 / 不适用、阈值两侧、可读性、格式合规与不合规、冲突与无冲突。
所有事实都是手写的（不读 ``references/``），与单测共用 ``mock_facts`` 契约。
"""

from __future__ import annotations

from tests.specs import mock_facts as mf

REVIEW = mf.REVIEW_DATE

# 只有带 ``_mm`` 参数的规则需要真实正文（编译器会把参数与正文里的阈值交叉校验），
# 其余规则的阈值都写在 checks.params 里，正文占位即可。
RULE_TEXTS = {
    "B001": {
        "3.0": "B001（测试用规则正文）：市场 Q、桌面灯、可充电的单件商品须提交包装实拍图与关联证明文件；"
               "包装最长边不小于 100mm 时标签须印制或粘贴在外包装上。",
        "3.1": "B001（测试用规则正文）：市场 Q、桌面灯、可充电的单件商品须提交包装实拍图与关联证明文件；"
               "包装最长边不小于 80mm 时标签须印制或粘贴在外包装上。",
    },
}


def rule_text(rule: str, version: str) -> str | None:
    return RULE_TEXTS.get(rule, {}).get(version)


def F(name: str, value: str | None, status: str = "value") -> dict:
    return mf.field(name, value, status)


def PK(model: str | None = "EDU-753", num: str | None = "QLAB-753826",
       pid: str = "pkg-label-1", **kw) -> dict:
    return mf.package_panel(pid, model=model, number=num, **kw)


def PKF(fields, pid: str = "pkg-1", **kw) -> dict:
    return mf.panel(pid, fields, **kw)


def DOCF(fields, pid: str = "doc-1", **kw) -> dict:
    return mf.panel(pid, fields, kind="document", **kw)


def U(
    uid: str,
    *,
    version: str = "3.0",
    declared: dict | None = None,
    package: list | None = None,
    document: list | None = None,
    lines: list | None = None,
    marks: list | None = None,
    grid: dict | None = None,
    extra_pages: list | None = None,
    review_date: str = REVIEW,
    expect: tuple[str, str] = ("pass", "applicable"),
) -> dict:
    return {
        "id": uid,
        "version": version,
        "declared": declared,
        "package": package if package is not None else [PK()],
        "document": document if document is not None else [DEFAULT_DOC()],
        "lines": lines or [],
        "marks": marks or [],
        "grid": grid,
        "extra_pages": extra_pages or [],
        "review_date": review_date,
        "expect": expect,
    }


def DEFAULT_DOC() -> dict:
    return mf.document_panel()


def G(name: str, rule: str, units: list[dict], why: str = "") -> dict:
    return {"name": name, "rule": rule, "units": units, "why": why}


# ---------------------------------------------------------------------------
# B001（基础规则，两版本）
# ---------------------------------------------------------------------------

B001 = [
    G(
        "B001 适用性闸门",
        "B001",
        [
            U("b001-applicable", package=[PK()], expect=("pass", "applicable")),
            U("b001-not-applicable-power", declared={"power_mode": "插电式"}, package=[PK()],
              expect=("pass", "not_applicable")),
            U("b001-not-applicable-category", declared={"category": "家具"}, package=[PK()],
              expect=("pass", "not_applicable")),
        ],
        why="只有申报三条件都成立才进入实体检查；明确不满足即 not_applicable，不是 reject。",
    ),
    G(
        "B001 阈值与载体",
        "B001",
        [
            U("b001-90mm-printed-30", declared={"package_longest_edge_mm": 90}, package=[PK()],
              expect=("pass", "applicable")),
            U("b001-90mm-tag-connected-30", version="3.0", declared={"package_longest_edge_mm": 90},
              package=[PK(carrier_type="tag", connection_visible=True)], expect=("pass", "applicable")),
            U("b001-90mm-tag-31", version="3.1", declared={"package_longest_edge_mm": 90},
              package=[PK(carrier_type="tag", connection_visible=True)], expect=("reject", "applicable")),
            U("b001-79mm-tag-31", version="3.1", declared={"package_longest_edge_mm": 79},
              package=[PK(carrier_type="tag", connection_visible=True)], expect=("pass", "applicable")),
        ],
        why="同一张 90mm 附签在 3.0 合规、3.1 不合规；阈值与载体是两个独立维度。",
    ),
    G(
        "B001 有效期闭区间",
        "B001",
        [
            U("b001-end-day", document=[mf.document_panel(end=REVIEW)], expect=("pass", "applicable")),
            U("b001-end-day-minus1", document=[mf.document_panel(end="2029-07-11")],
              expect=("reject", "applicable")),
            U("b001-start-after-end", document=[mf.document_panel(start="2029-08-01")],
              expect=("reject", "applicable")),
        ],
        why="审核基准日与截止日同一天仍有效；起止日倒序是格式违规。",
    ),
    G(
        "B001 材料编号格式",
        "B001",
        [
            U("b001-number-ok", expect=("pass", "applicable")),
            U("b001-number-5digits", package=[PK(num="QLAB-75382")], expect=("reject", "applicable")),
        ],
        why="QLAB- + 恰好 6 位；少一位是明确违规，不是不可读。",
    ),
    G(
        "B001 不可读与缺失",
        "B001",
        [
            U("b001-number-unreadable", package=[PK(number_status="unreadable")],
              expect=("ambiguous", "applicable")),
            U("b001-number-missing", package=[PK(num=None, number_status="missing")],
              expect=("reject", "applicable")),
        ],
        why="看不清 → 证据不足；整行明确没有该字段 → 缺失。两者不能互换。",
    ),
    G(
        "B001 同包装材料冲突",
        "B001",
        [
            U("b001-conflict-two-numbers",
              package=[PK(num="QLAB-753826", pid="p1"), PK(num="QLAB-753827", pid="p2")],
              expect=("ambiguous", "applicable")),
            U("b001-single-label", package=[PK()], expect=("pass", "applicable")),
        ],
        why="同一包装两张未作废标签、编号不同 → 材料冲突，冲突优先于其他检查。",
    ),
    G(
        "B001 证明文件字段",
        "B001",
        [
            U("b001-doc-ok", expect=("pass", "applicable")),
            U("b001-doc-covers-missing",
              document=[DOCF([F("材料编号", "QLAB-753826"), F("覆盖型号", None, "missing"),
                              F("有效起始日", "2029-01-01"), F("有效截止日", REVIEW)])],
              expect=("reject", "applicable")),
        ],
        why="证明文件四个字段缺一不可；覆盖型号缺失是违规。",
    ),
]

# ---------------------------------------------------------------------------
# F02 商品身份与型号 R007—R012
# ---------------------------------------------------------------------------

F02 = [
    G("R007 包装型号与申报一致", "R007", [
        U("r007-ok", package=[PK()], expect=("pass", "applicable")),
        U("r007-other-model", package=[PK(model="EDU-999")], expect=("reject", "applicable")),
    ]),
    G("R008 套装组件集合", "R008", [
        U("r008-set-equal",
          declared={"scenario": {"is_multi_pack": True},
                    "declared_component_models": ["EDU-753", "EDU-268"]},
          package=[PKF([F("型号", "EDU-753"), F("组件型号", "EDU-753、EDU-268")])],
          expect=("pass", "applicable")),
        U("r008-set-missing-one",
          declared={"scenario": {"is_multi_pack": True},
                    "declared_component_models": ["EDU-753", "EDU-268"]},
          package=[PKF([F("型号", "EDU-753"), F("组件型号", "EDU-753")])],
          expect=("reject", "applicable")),
    ], why="集合比较，重复不增加覆盖。"),
    G("R009 多件序列号", "R009", [
        U("r009-distinct", declared={"declared_quantity": 2},
          package=[PKF([F("型号", "EDU-753"), F("序列号", "SN-001"), F("序列号", "SN-002")])],
          expect=("pass", "applicable")),
        U("r009-duplicate", declared={"declared_quantity": 2},
          package=[PKF([F("型号", "EDU-753"), F("序列号", "SN-001"), F("序列号", "SN-001")])],
          expect=("reject", "applicable")),
    ]),
    G("R010 主型号优先于兼容型号", "R010", [
        U("r010-primary", package=[PKF([F("主型号", "EDU-753"), F("兼容型号", "EDU-100")])],
          expect=("pass", "applicable")),
        U("r010-compat-only", package=[PKF([F("主型号", "EDU-100"), F("兼容型号", "EDU-753")])],
          expect=("reject", "applicable")),
    ]),
    G("R011 old_model 替代关系", "R011", [
        U("r011-declared-relation",
          declared={"old_model": "EDU-100"},
          package=[PKF([F("型号", "EDU-100")])],
          document=[DOCF([F("材料编号", "QLAB-753826"), F("覆盖型号", "EDU-100 → EDU-753"),
                          F("有效起始日", "2029-01-01"), F("有效截止日", REVIEW)])],
          expect=("pass", "applicable")),
        U("r011-parallel-listing",
          declared={"old_model": "EDU-100"},
          package=[PKF([F("型号", "EDU-100")])],
          document=[DOCF([F("材料编号", "QLAB-753826"), F("覆盖型号", "EDU-100、EDU-753"),
                          F("有效起始日", "2029-01-01"), F("有效截止日", REVIEW)])],
          expect=("reject", "applicable")),
    ], why="只并列两个型号不构成替代关系。"),
    G("R012 数字 0/1 与字母 O/I", "R012", [
        U("r012-exact", declared={"declared_model": "0E1"}, package=[PK(model="0E1")],
          expect=("pass", "applicable")),
        U("r012-confusable", declared={"declared_model": "0E1"}, package=[PK(model="OE1")],
          expect=("reject", "applicable")),
    ]),
]

# ---------------------------------------------------------------------------
# F03 字段完整性与格式 R013—R018
# ---------------------------------------------------------------------------

F03 = [
    G("R013 材料编号格式", "R013", [
        U("r013-ok", expect=("pass", "applicable")),
        U("r013-five-digits", package=[PK(num="QLAB-75382")], expect=("reject", "applicable")),
    ]),
    G("R014 批次号日期与时序", "R014", [
        U("r014-leap", package=[PKF([F("型号", "EDU-753"), F("批次号", "20320229-753")])],
          expect=("pass", "applicable")),
        U("r014-not-leap", package=[PKF([F("型号", "EDU-753"), F("批次号", "20310229-753")])],
          expect=("reject", "applicable")),
    ]),
    G("R015 件数写法", "R015", [
        U("r015-integer", package=[PKF([F("型号", "EDU-753"), F("件数", "3件")])],
          expect=("pass", "applicable")),
        U("r015-decimal", package=[PKF([F("型号", "EDU-753"), F("件数", "3.5件")])],
          expect=("reject", "applicable")),
    ]),
    G("R016 支持地址", "R016", [
        U("r016-https", package=[PKF([F("型号", "EDU-753"), F("支持地址", "https://q.example.com/light")])],
          expect=("pass", "applicable")),
        U("r016-http", package=[PKF([F("型号", "EDU-753"), F("支持地址", "http://q.example.com/light")])],
          expect=("reject", "applicable")),
    ]),
    G("R017 启用日与截止日", "R017", [
        U("r017-ordered", package=[PKF([F("型号", "EDU-753"), F("启用日", "2029-01-01"),
                                       F("截止日", "2029-12-31")])], expect=("pass", "applicable")),
        U("r017-reversed", package=[PKF([F("型号", "EDU-753"), F("启用日", "2029-12-31"),
                                        F("截止日", "2029-01-01")])], expect=("reject", "applicable")),
    ]),
    G("R018 双语字段", "R018", [
        U("r018-both", declared={"language_mode": "双语"},
          package=[PKF([F("产品名称", "桌面灯"), F("Product Name", "Desk Lamp")])],
          expect=("pass", "applicable")),
        U("r018-missing-en", declared={"language_mode": "双语"},
          package=[PKF([F("产品名称", "桌面灯")])], expect=("reject", "applicable")),
    ]),
]

# ---------------------------------------------------------------------------
# F06 警示与说明内容 R031—R036
# ---------------------------------------------------------------------------

F06 = [
    G("R031 六字文案完整", "R031", [
        U("r031-full", lines=["仅供练习使用"], expect=("pass", "applicable")),
        U("r031-partial", lines=["练习用"], expect=("reject", "applicable")),
    ]),
    G("R032 互斥文案", "R032", [
        U("r032-indoor-only", lines=["仅供室内使用"], expect=("pass", "applicable")),
        U("r032-indoor-and-outdoor", lines=["仅供室内使用", "适合室外长期放置"],
          expect=("reject", "applicable")),
    ]),
    G("R033 组装步骤", "R033", [
        U("r033-ordered", lines=["1 连接底座", "2 固定主体", "3 检查连接"], expect=("pass", "applicable")),
        U("r033-missing-step", lines=["1 连接底座", "3 检查连接"], expect=("reject", "applicable")),
    ]),
    G("R034 拆卸说明", "R034", [
        U("r034-both", declared={"scenario": {"can_disassemble_in_storage": True}},
          lines=["使用时不可拆卸", "收纳时可拆卸"], expect=("pass", "applicable")),
        U("r034-missing-storage", declared={"scenario": {"can_disassemble_in_storage": True}},
          lines=["使用时不可拆卸"], expect=("reject", "applicable")),
    ]),
    G("R035 语言模式文案", "R035", [
        U("r035-zh", declared={"language_mode": "中文"}, lines=["保持干燥"], expect=("pass", "applicable")),
        U("r035-en-with-zh", declared={"language_mode": "英文"}, lines=["保持干燥"],
          expect=("reject", "applicable")),
    ]),
    G("R036 否定词", "R036", [
        U("r036-correct", lines=["请勿倒置"], expect=("pass", "applicable")),
        U("r036-missing-negation", lines=["请倒置"], expect=("reject", "applicable")),
    ]),
]

# ---------------------------------------------------------------------------
# F07 参数与数值关系 R037—R042
# ---------------------------------------------------------------------------

F07 = [
    G("R037 容量一致", "R037", [
        U("r037-equal", declared={"declared_capacity_ml": 500},
          package=[PKF([F("型号", "EDU-753"), F("容量", "500 mL")])], expect=("pass", "applicable")),
        U("r037-other", declared={"declared_capacity_ml": 500},
          package=[PKF([F("型号", "EDU-753"), F("容量", "600 mL")])], expect=("reject", "applicable")),
    ]),
    G("R038 净重不大于总重", "R038", [
        U("r038-ordered", package=[PKF([F("型号", "EDU-753"), F("净重", "500 g"), F("总重", "600 g")])],
          expect=("pass", "applicable")),
        U("r038-reversed", package=[PKF([F("型号", "EDU-753"), F("净重", "700 g"), F("总重", "600 g")])],
          expect=("reject", "applicable")),
    ]),
    G("R039 可调高度含申报值", "R039", [
        U("r039-inside", declared={"declared_height_cm": 75},
          package=[PKF([F("型号", "EDU-753"), F("可调高度", "50-80 cm")])], expect=("pass", "applicable")),
        U("r039-outside", declared={"declared_height_cm": 75},
          package=[PKF([F("型号", "EDU-753"), F("可调高度", "50-70 cm")])], expect=("reject", "applicable")),
    ]),
    G("R040 三类填充物合计 100%", "R040", [
        U("r040-sum-100", package=[PKF([F("型号", "EDU-753"), F("填充物", "30%、30%、40%")])],
          expect=("pass", "applicable")),
        U("r040-sum-90", package=[PKF([F("型号", "EDU-753"), F("填充物", "30%、30%、30%")])],
          expect=("reject", "applicable")),
    ]),
    G("R041 正背面标称重量 1%", "R041", [
        U("r041-within-1pct",
          package=[PKF([F("型号", "EDU-753"), F("标称重量", "750 g")])],
          extra_pages=[mf.page("m-package-2", [PKF([F("标称重量", "742.5 g")], pid="pkg-2")],
                               face_id="back")],
          expect=("pass", "applicable")),
        U("r041-beyond-1pct",
          package=[PKF([F("型号", "EDU-753"), F("标称重量", "750 g")])],
          extra_pages=[mf.page("m-package-2", [PKF([F("标称重量", "730 g")], pid="pkg-2")],
                               face_id="back")],
          expect=("reject", "applicable")),
    ], why="恰好 1%（7.5g）允许，超过 1% 不允许。"),
    G("R042 生产后 30 天内", "R042", [
        U("r042-day-30", declared={"production_date": "2029-01-01"}, review_date="2029-01-31",
          package=[PKF([F("型号", "EDU-753")])], expect=("pass", "applicable")),
        U("r042-day-31", declared={"production_date": "2029-01-01"}, review_date="2029-02-01",
          package=[PKF([F("型号", "EDU-753")])], expect=("reject", "applicable")),
    ]),
]

# ---------------------------------------------------------------------------
# F08 证明文件结构与时效 R043—R048
# ---------------------------------------------------------------------------

F08 = [
    G("R043 首页材料编号", "R043", [
        U("r043-present", expect=("pass", "applicable")),
        U("r043-absent",
          document=[DOCF([F("覆盖型号", "EDU-753"), F("有效起始日", "2029-01-01"),
                          F("有效截止日", REVIEW)])], expect=("reject", "applicable")),
    ]),
    G("R044 证明文件有效期", "R044", [
        U("r044-in-window", expect=("pass", "applicable")),
        U("r044-expired", document=[mf.document_panel(end="2029-06-01")],
          expect=("reject", "applicable")),
    ]),
    G("R045 覆盖型号逐项列出", "R045", [
        U("r045-listed", document=[mf.document_panel(covers="EDU-753、EDU-100")],
          expect=("pass", "applicable")),
        U("r045-wildcard", document=[mf.document_panel(covers="EDU-*")],
          expect=("reject", "applicable")),
    ]),
    G("R046 作废标记", "R046", [
        U("r046-clear", document=[mf.document_panel()], expect=("pass", "applicable")),
        U("r046-voided",
          document=[DOCF([F("材料编号", "QLAB-753826"), F("覆盖型号", "EDU-753"),
                          F("有效起始日", "2029-01-01"), F("有效截止日", REVIEW)], voided=True)],
          expect=("reject", "applicable")),
    ]),
    G("R047 证明文件版本", "R047", [
        U("r047-same", declared={"required_document_version": "v1"},
          document=[DOCF([F("材料编号", "QLAB-753826"), F("覆盖型号", "EDU-753"),
                          F("版本", "v1"), F("有效起始日", "2029-01-01"),
                          F("有效截止日", REVIEW)])], expect=("pass", "applicable")),
        U("r047-newer", declared={"required_document_version": "v1"},
          document=[DOCF([F("材料编号", "QLAB-753826"), F("覆盖型号", "EDU-753"),
                          F("版本", "v2"), F("有效起始日", "2029-01-01"),
                          F("有效截止日", REVIEW)])], expect=("reject", "applicable")),
    ]),
    G("R048 撤回日期", "R048", [
        U("r048-before", declared={"withdrawal_date": "2029-07-01"}, review_date="2029-06-01",
          expect=("pass", "applicable")),
        U("r048-on-day", declared={"withdrawal_date": "2029-07-01"}, review_date="2029-07-01",
          expect=("reject", "applicable")),
    ]),
]

# ---------------------------------------------------------------------------
# F09 跨材料关系核验 R049—R054
# ---------------------------------------------------------------------------

F09 = [
    G("R049 三方编号一致", "R049", [
        U("r049-same", declared={"declared_material_number": "QLAB-753826"},
          expect=("pass", "applicable")),
        U("r049-doc-differs", declared={"declared_material_number": "QLAB-753826"},
          document=[mf.document_panel(number="QLAB-753827")], expect=("reject", "applicable")),
    ]),
    G("R050 组件-型号配对", "R050", [
        U("r050-pairs-ok",
          declared={"declared_components": [{"component_id": "T1", "model": "P279"}]},
          document=[DOCF([F("材料编号", "QLAB-753826"), F("型号", "P279")])],
          grid={"row_ids": ["T1"], "col_ids": ["P279"],
                "cells": [{"row_id": "T1", "col_id": "P279", "state": "present",
                           "bbox": [0.3, 0.3, 0.4, 0.4]}]},
          expect=("pass", "applicable")),
        U("r050-pairs-swapped",
          declared={"declared_components": [{"component_id": "T1", "model": "P279"}]},
          document=[DOCF([F("材料编号", "QLAB-753826"), F("型号", "P279")])],
          grid={"row_ids": ["T1"], "col_ids": ["P279", "P438"],
                "cells": [{"row_id": "T1", "col_id": "P438", "state": "present",
                           "bbox": [0.3, 0.3, 0.4, 0.4]}]},
          expect=("reject", "applicable")),
    ], why="集合相同但配对错误仍不符合。"),
    G("R051 批次号落在区间内", "R051", [
        U("r051-inside",
          package=[PKF([F("型号", "EDU-753"), F("批次号", "150")])],
          document=[DOCF([F("材料编号", "QLAB-753826"), F("覆盖型号", "EDU-753"),
                          F("批次范围", "100-200"), F("有效起始日", "2029-01-01"),
                          F("有效截止日", REVIEW)])],
          expect=("pass", "applicable")),
        U("r051-outside",
          package=[PKF([F("型号", "EDU-753"), F("批次号", "250")])],
          document=[DOCF([F("材料编号", "QLAB-753826"), F("覆盖型号", "EDU-753"),
                          F("批次范围", "100-200"), F("有效起始日", "2029-01-01"),
                          F("有效截止日", REVIEW)])],
          expect=("reject", "applicable")),
    ]),
    G("R052 规格对应申报型号", "R052", [
        U("r052-match",
          package=[PKF([F("型号", "EDU-753"), F("规格", "A1")])],
          document=[DOCF([F("材料编号", "QLAB-753826"), F("覆盖型号", "EDU-753"),
                          F("规格", "A1"), F("有效起始日", "2029-01-01"),
                          F("有效截止日", REVIEW)])],
          expect=("pass", "applicable")),
        U("r052-mismatch",
          package=[PKF([F("型号", "EDU-753"), F("规格", "B2")])],
          document=[DOCF([F("材料编号", "QLAB-753826"), F("覆盖型号", "EDU-753"),
                          F("规格", "A1"), F("有效起始日", "2029-01-01"),
                          F("有效截止日", REVIEW)])],
          expect=("reject", "applicable")),
    ]),
    G("R053 包装与证明附图锚点", "R053", [
        U("r053-match",
          package=[PK()],
          document=[DOCF([F("材料编号", "QLAB-753826"), F("型号", "EDU-753")])],
          expect=("pass", "applicable")),
        U("r053-number-differs",
          package=[PK()],
          document=[DOCF([F("材料编号", "QLAB-753827"), F("型号", "EDU-753")])],
          expect=("reject", "applicable")),
    ]),
    G("R054 同号证明文件主体冲突", "R054", [
        U("r054-single", expect=("pass", "applicable")),
        U("r054-two-subjects",
          document=[DOCF([F("材料编号", "QLAB-753826"), F("覆盖型号", "EDU-753"),
                          F("联系方名称", "甲"), F("有效起始日", "2029-01-01"),
                          F("有效截止日", REVIEW)], pid="doc-1"),
                    DOCF([F("材料编号", "QLAB-753826"), F("覆盖型号", "EDU-753"),
                          F("联系方名称", "乙"), F("有效起始日", "2029-01-01"),
                          F("有效截止日", REVIEW)], pid="doc-2")],
          expect=("ambiguous", "applicable")),
    ]),
]

# ---------------------------------------------------------------------------
# F10 适用条件与规则边界 R055—R060
# ---------------------------------------------------------------------------

F10 = [
    G("R055 充电说明的适用条件", "R055", [
        U("r055-rechargeable-missing",
          package=[PKF([F("型号", "EDU-753")])], expect=("reject", "applicable")),
        U("r055-plugged-not-applicable", declared={"power_mode": "插电式"},
          package=[PKF([F("型号", "EDU-753")])], expect=("pass", "not_applicable")),
    ], why="维度不同：一个是适用但不满足，一个是根本不适用。"),
    G("R056 多件时需内含物清单", "R056", [
        U("r056-multi-with-list", declared={"declared_quantity": 2},
          package=[PKF([F("型号", "EDU-753"), F("内含物", "底座×1、主体×1")])],
          expect=("pass", "applicable")),
        U("r056-single-not-applicable", declared={"declared_quantity": 1},
          package=[PKF([F("型号", "EDU-753")])], expect=("pass", "not_applicable")),
    ]),
    G("R057 编号载体二选一", "R057", [
        U("r057-printed", package=[PK()], expect=("pass", "applicable")),
        U("r057-tag-not-connected", package=[PK(carrier_type="tag", connection_visible=False)],
          expect=("reject", "applicable")),
    ]),
    G("R058 生产日期决定型号前缀", "R058", [
        U("r058-old", declared={"production_date": "2025-12-31"},
          package=[PKF([F("型号", "OLD-753")])], expect=("pass", "applicable")),
        U("r058-new-date-old-prefix", declared={"production_date": "2026-01-01"},
          package=[PKF([F("型号", "OLD-753")])], expect=("reject", "applicable")),
    ]),
    G("R059 蓝版练习盒的空心圆冲突", "R059", [
        U("r059-red-with-circle", declared={"scenario": {"is_practice_box": True}},
          package=[PKF([F("型号", "EDU-753")])],
          marks=[{"shape": "circle", "outline_only": True, "inner_text": "",
                  "bbox": [0.4, 0.2, 0.5, 0.3]}],
          expect=("pass", "applicable")),
        U("r059-blue-conflict", declared={"scenario": {"is_practice_box": True},
                                          "declared_color_version": "蓝色"},
          package=[PKF([F("型号", "EDU-753")])],
          expect=("ambiguous", "applicable")),
    ]),
    G("R060 较小练习盒的附签缺口", "R060", [
        U("r060-on-package", declared={"scenario": {"is_practice_box": True}},
          package=[PKF([F("型号", "EDU-753")])], expect=("pass", "applicable")),
        U("r060-tag-small", declared={"scenario": {"is_practice_box": True},
                                      "package_longest_edge_mm": 35},
          package=[PKF([F("型号", "EDU-753")], carrier_type="tag", connection_visible=True)],
          expect=("ambiguous", "applicable")),
    ], why="“较小”没有阈值，只能 ambiguous，不能猜。"),
]

GROUPS: list[dict] = B001 + F02 + F03 + F06 + F07 + F08 + F09 + F10
