"""KG-006 整图离线构建。运行 python -m app.agent.kg_build --help。"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import time
from dataclasses import asdict
from itertools import chain
from pathlib import Path

from pydantic import TypeAdapter

from app.agent import kg
from app.agent.kg_inputs import Snapshot, prepare
from app.agent.kg_store import GraphReader, GraphStore, input_digest
from app.config import AppSettings, settings

_CODEC = TypeAdapter(Snapshot)


def _version(payload: str) -> str:
    return "kg6-" + hashlib.sha256(payload.encode()).hexdigest()


def encode_snapshot(data: Snapshot) -> tuple[str, str]:
    payload = _CODEC.dump_json(data).decode()
    return payload, _version(payload)


def decode_snapshot(payload: str, version: str, scope: str, mode: str) -> Snapshot:
    if _version(payload) != version:
        raise ValueError(f"快照摘要与版本不符 {version}")
    data = _CODEC.validate_json(payload)
    m = data.manifest
    if (m["format"], m["kg_version"], m["scope"], m["mode"]) != (1, kg.SCHEMA_VERSION, scope, mode):
        raise ValueError("快照格式、契约、品牌范围或构建模式不符")
    if m["digest"] != input_digest(chain(data.entities, data.edges, data.fields)):
        raise ValueError("快照内容与输入摘要不符")
    return data


def active_snapshot(view: GraphReader, mode: str) -> Snapshot:
    build = view.build
    if build is None:
        raise ValueError("尚无生效快照")
    payload = view.snapshot(build.version, verify_active=True)
    data = decode_snapshot(payload, build.version, build.scope, mode)
    if build.digest != data.manifest["digest"]:
        raise ValueError("生效版本的输入摘要不符")
    return data


def _diff(previous: Snapshot | None, current: Snapshot) -> dict:
    """比较业务键，不用数组下标判断新增和删除。单个事实可有多条来源。"""

    def indexes(data):
        if data is None:
            return {}, {}, {}
        nodes = {n.key: n for n in data.entities}
        links = {}
        for e in data.edges:
            links.setdefault((e.source, e.label, e.target), []).append(e)
        fields = {(f.evidence.ref, f.evidence.location): f for f in data.fields}
        return nodes, links, fields

    result = {}
    for name, a, b in zip(("entities", "edges", "fields"), indexes(previous), indexes(current), strict=True):
        result[name] = {
            "added": len(b.keys() - a.keys()),
            "removed": len(a.keys() - b.keys()),
            "changed": sum(a[k] != b[k] for k in a.keys() & b.keys()),
        }
    return result


def run(action: str, app: AppSettings = settings, *, terms_only=False, version: str | None = None) -> dict:
    """check 不建库。build 重新预检，可用 version 锁定已审核的候选内容。"""
    if action not in {"check", "build", "verify", "history", "rollback"}:
        raise ValueError(f"未知命令 {action}")
    if action == "rollback" and not version:
        raise ValueError("rollback 必须指定 --version")
    if action == "history" and version:
        raise ValueError("history 不接受 --version")
    mode = "terms-only" if terms_only else "full"
    # 两种模式不共用目标库，即使本机没有商品档案也不能用词库覆盖整图。
    target = app.model_copy(update={"data_dir": app.data_dir / "terms-only"}) if terms_only else app
    store = GraphStore(target)
    result = {"action": action, "database": str(store.path), "mode": mode}
    if action in ("check", "build"):
        data = prepare(app, terms_only=terms_only, scope=store.scope)
        payload, candidate = encode_snapshot(data)
        if version and candidate != version:
            raise ValueError(f"与预检版本不符，当前候选 {candidate}")
        version = candidate
        if action == "check":
            return {**result, "version": version, "manifest": data.manifest}
        store.initialize()
    with store.read() as view:
        previous = view.build
        if action == "history":
            return {**result, "active": previous.version if previous else None, "versions": view.versions()}
        if action == "verify":
            current = active_snapshot(view, mode)
            if version and previous.version != version:
                raise ValueError(f"生效版本不符，当前为 {previous.version}")
            return {**result, "build": asdict(previous), "manifest": current.manifest}
        if action == "rollback":
            payload = view.snapshot(version)
            # 允许从完好的回放材料修复被误改的事实表。差异针对上次发布的材料，
            # 不将已经损坏的现场当作受信任的版本。目标仍须通过摘要与重放校验。
            old = None
            if previous:
                try:
                    old = decode_snapshot(view.snapshot(previous.version), previous.version, store.scope, mode)
                except ValueError:
                    result["warning"] = "原快照不可读，不报告版本差异"
        else:
            old = active_snapshot(view, mode) if previous else None
        if action == "build" and previous and previous.version == version:
            return {
                **result,
                "build": asdict(previous),
                "manifest": old.manifest,
                "unchanged": True,
                "delta": _diff(old, old),
            }

    # 先验证将要保存的回放材料可以无损解码。回滚不读取当前工作区的源文件。
    data = decode_snapshot(payload, version, store.scope, mode)
    build = store.publish(
        version,
        data.entities,
        data.edges,
        product_fields=data.fields,
        snapshot=payload,
        expected_active=previous,
    )
    with store.read() as view:
        if view.build != build:
            raise RuntimeError("发布后生效版本已变化，请复核 history")
        active_snapshot(view, mode)
    return {
        **result,
        "build": asdict(build),
        "manifest": data.manifest,
        "unchanged": False,
        "delta": None if previous and old is None else _diff(old, data),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="预检、发布、校验、列出或回滚本地整图快照")
    parser.add_argument("action", choices=["check", "build", "verify", "history", "rollback"])
    parser.add_argument("--version", help="指定预检版本、生效版本或要恢复的历史版本")
    parser.add_argument("--terms-only", action="store_true", help="仅术语和受控概念，独立存储")
    parser.add_argument("--data-dir", type=Path, default=settings.data_dir)
    parser.add_argument("--content-dir", type=Path, default=settings.content_dir)
    args = parser.parse_args(argv)
    app = settings.model_copy(update={"data_dir": args.data_dir, "content_dir": args.content_dir})
    started = time.perf_counter()
    try:
        result = run(args.action, app, terms_only=args.terms_only, version=args.version)
    except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
        print(f"KG-006 {args.action} 失败：{exc}", file=sys.stderr)
        return 1
    result["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
