"""KG-010 只读质量统计。python -m eval.graph_quality --help"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from app.agent import kg_build, kg_inputs
from app.agent.kg_store import GraphStore
from app.config import AppSettings, settings
from app.services.lolibrary_backfill import path_for
from eval.graph_cases import ROOT
from eval.graph_metrics import compare, input_metrics, metrics
from eval.graph_quality_report import markdown
from eval.graph_results import review

# 原始异常可能含私有字段、文件路径或 Pydantic 输入片段。报告只写固定状态。
_BAD_INPUT = (OSError, ValueError, RuntimeError, KeyError, TypeError, sqlite3.Error)


def _inputs(app, scope, terms_only):
    if not terms_only:
        missing = [
            name
            for name, path in (("catalog", app.lolibrary_catalog_path), ("details", path_for(app)))
            if not path.is_file()
        ]
        if missing:
            return {"status": "not_installed", "missing_files": missing}
    try:
        check = kg_inputs.inspect_inputs(app, scope=scope, terms_only=terms_only)
        _, version = kg_build.encode_snapshot(check.snapshot)
    except kg_inputs.ProductImportError:
        return {"status": "import_failed"}
    except _BAD_INPUT:
        return {"status": "precheck_failed"}
    return {
        "status": "checked",
        "version": version,
        "files_sha256": {path.name: digest for path, digest in check.source_digests.items()},
        **input_metrics(check.vocabulary, check.products),
    }


def collect(
    app: AppSettings = settings, *, terms_only=False, previous: str | None = None, results: Path | None = None
) -> dict:
    mode = "terms-only" if terms_only else "full"
    target = app.model_copy(update={"data_dir": app.data_dir / "terms-only"}) if terms_only else app
    store = GraphStore(target)
    inputs = _inputs(app, store.scope, terms_only)
    technical = {
        "mode": mode,
        "scope": store.scope,
        "snapshot": "missing",
        "inputs": inputs["status"],
        "history": "not_requested" if previous is None else "unverified",
    }
    result = {
        "format": 1,
        "technical": technical,
        "inputs": inputs,
        "content": None,
        "comparison": None,
        "evaluation": {"status": "not_requested"},
    }
    if results is not None:
        try:
            result["evaluation"] = review(results)
        except FileNotFoundError:
            result["evaluation"] = {"status": "missing"}
        except _BAD_INPUT:
            result["evaluation"] = {"status": "invalid"}

    if not store.path.is_file():
        return result
    # 与 KG-006 verify 走同一个只读事务，同时固定历史材料，避免两次打开跨越发布。
    old = None
    try:
        with store.read() as view:
            if view.build is None:
                return result
            current = kg_build.active_snapshot(view, mode)
            version = view.build.version
            if previous is not None:
                try:
                    old = kg_build.decode_snapshot(view.snapshot(previous), previous, store.scope, mode)
                    technical.update(history="verified", previous=previous)
                except _BAD_INPUT:
                    technical["history"] = "invalid"
    except _BAD_INPUT:
        technical["snapshot"] = "invalid"
        return result

    m = current.manifest
    technical.update(
        snapshot="verified",
        version=version,
        manifest={
            k: m[k]
            for k in (
                "format",
                "kg_version",
                "digest",
                "references_digest",
                "ontology_digest",
                "entities",
                "edges",
                "evidence",
                "field_status",
            )
        },
    )
    if m["products"]:
        technical["products"] = {k: m["products"][k] for k in ("counts", "intersection", "warning_counts")}
    if inputs["status"] == "checked":
        technical["inputs"] = "matched" if inputs["version"] == version else "different"
    result["content"] = metrics(current)
    if old is not None:
        result["comparison"] = compare(old, current)
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=settings.data_dir)
    parser.add_argument("--content-dir", type=Path, default=settings.content_dir)
    parser.add_argument("--terms-only", action="store_true", help="读取 KG-006 独立词库")
    parser.add_argument("--previous", help="对照同库历史版本的完整 kg6- ID")
    parser.add_argument("--results", type=Path, help="KG-009 逐题 results.jsonl，不提供则标为未验证")
    parser.add_argument("--out", type=Path, help="新建目录，默认使用 eval/reports/quality-时间戳")
    args = parser.parse_args(argv)
    app = settings.model_copy(update={"data_dir": args.data_dir, "content_dir": args.content_dir})
    result = collect(app, terms_only=args.terms_only, previous=args.previous, results=args.results)
    out = args.out or ROOT / "reports" / datetime.now().strftime("quality-%Y%m%d-%H%M%S-%f")
    try:
        out.mkdir(parents=True, exist_ok=False)
        with (out / "quality.json").open("x", encoding="utf8", newline="\n") as f:
            json.dump(result, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
        with (out / "report.md").open("x", encoding="utf8", newline="\n") as f:
            f.write(markdown(result))
    except OSError:
        print("输出失败，请指定可写且尚不存在的目录。", file=sys.stderr)
        return 1
    print(out / "report.md")
    checks = result["technical"]
    return int(
        checks["snapshot"] != "verified"
        or checks["inputs"] != "matched"
        or checks["history"] not in ("not_requested", "verified")
        or result["evaluation"]["status"] in ("missing", "invalid", "incomplete")
        or result["evaluation"].get("statuses", {}).get("error", 0) > 0
    )


if __name__ == "__main__":
    raise SystemExit(main())
