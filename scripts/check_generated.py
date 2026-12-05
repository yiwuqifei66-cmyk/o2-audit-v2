"""校验"生成物"没有被手工改动（A-REUSE-02 的可核对部分）。

思路：生成物都只应由脚本产出。先给每份生成物算一次内容摘要，再按脚本重跑一遍，比较前后摘要——
摘要变化就说明有人绕过脚本手改过，或者生成逻辑改了但忘了重跑。

注意：这里比较的是"重跑前后的内容"，与是否已经 commit 无关，
所以工作区里还有未提交的生成物时也不会误报。

用法（仓库根目录）：

    python scripts/check_generated.py          # 0=干净，1=有漂移
    python scripts/check_generated.py --json
    python scripts/check_generated.py --no-regenerate   # 只报当前未提交的生成物
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

# 所有"只能由脚本产出"的文件/目录（相对仓库根）
GENERATED: list[str] = [
    "o2audit_v2/rules/ledger.csv",
    "o2audit_v2/rules/dependency_graph.json",
    "docs/sop",
    "docs/policy.md",
    "docs/sop-B001-3.0.md",
    "docs/sop-B001-3.1.md",
    "tests/contrast/export",
]

GENERATORS = [
    ["scripts/gen_ledger_docs.py"],
    ["scripts/export_sop.py"],
    ["scripts/export_contrast_bundle.py"],
]


def run_generators() -> list[str]:
    failures = []
    for cmd in GENERATORS:
        proc = subprocess.run(
            [sys.executable, *cmd], cwd=ROOT, capture_output=True, text=True, encoding="utf-8"
        )
        if proc.returncode != 0:
            failures.append(f"{' '.join(cmd)} -> exit {proc.returncode}: {proc.stderr.strip()[:400]}")
    return failures


def _files() -> list[pathlib.Path]:
    out: list[pathlib.Path] = []
    for rel in GENERATED:
        path = ROOT / rel
        if path.is_dir():
            out.extend(sorted(p for p in path.rglob("*") if p.is_file()))
        elif path.is_file():
            out.append(path)
    return out


def snapshot() -> dict[str, str]:
    """生成物 → 内容摘要。"""
    result: dict[str, str] = {}
    for path in _files():
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        result[path.relative_to(ROOT).as_posix()] = digest
    return result


def drift(before: dict[str, str], after: dict[str, str]) -> list[str]:
    changed = [f"  M {path}" for path in sorted(before) if after.get(path) != before[path]]
    added = [f"  A {path}" for path in sorted(set(after) - set(before))]
    removed = [f"  D {path}" for path in sorted(set(before) - set(after))]
    return changed + added + removed


def uncommitted() -> list[str]:
    proc = subprocess.run(
        ["git", "status", "--porcelain", "--", *GENERATED],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return [line for line in proc.stdout.splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--no-regenerate", action="store_true", help="只看当前未提交的生成物")
    args = parser.parse_args(argv)

    if args.no_regenerate:
        pending = uncommitted()
        report = {"ok": not pending, "generator_failures": [], "drifted": pending}
    else:
        before = snapshot()
        failures = run_generators()
        after = snapshot()
        changed = drift(before, after)
        ok = not failures and not changed
        report = {"ok": ok, "generator_failures": failures, "drifted": changed}

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        if report["generator_failures"]:
            print("生成器执行失败：")
            print("\n".join(f"  - {f}" for f in report["generator_failures"]))
        if report["drifted"]:
            print("以下生成物与脚本重跑结果不一致（被手改过，或忘提交重跑结果）：")
            print("\n".join(report["drifted"]))
            print("\n修复：python scripts/gen_ledger_docs.py && python scripts/export_sop.py "
                  "&& python scripts/export_contrast_bundle.py。")
        if report["ok"]:
            print(f"OK：{len(GENERATED)} 个生成路径与脚本输出一致。")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
