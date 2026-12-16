"""合成档案，不打开真实 DATA_DIR。"""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from app.agent import kg
from app.agent.kg_lolibrary import import_lolibrary
from app.agent.kg_store import GraphStore
from app.config import AppSettings
from app.services.lolibrary_backfill import path_for

SAMPLE = Path(__file__).parent / "fixtures" / "kg005"


@pytest.fixture()
def app(workdir):
    return AppSettings(data_dir=workdir, brand_scope="jp", _env_file=None)


def sample(app):
    return import_lolibrary(app.model_copy(update={"data_dir": SAMPLE}))


def write_rows(app, catalog, details):
    app.lolibrary_dir.mkdir(exist_ok=True)
    for path, rows in [(app.lolibrary_catalog_path, catalog), (path_for(app), details)]:
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def selected(fields):
    return {f.name: f.parsed for f in fields if f.status == "selected"}


def test_sample_reconciles_union_and_ignores_failed_detail(app):
    batch = sample(app)
    report = batch.report
    assert report["catalog"]["lines"] == 6
    assert report["catalog"]["unique"] == report["details"]["unique"] == 5
    assert report["intersection"] == report["details"]["ok_unique"] == 4
    assert report["counts"] == {"imported": 3, "excluded": 1, "quarantined": 2}
    assert sum(report["counts"].values()) == report["union"] == 6
    assert report["excluded"] == {"demo-scope": "out_of_scope"}
    assert report["quarantined"] == {"demo-duplicate": "duplicate_conflict", "demo-orphan": "missing_catalog"}
    assert report["missing"]["original_price"] == {"count": 2, "rate": 2 / 3}
    assert "failed_detail" in report["warnings"]["demo-failed"]
    failed = [f for f in batch.fields if f.evidence.ref == "demo-failed"]
    assert all(f.evidence.location.startswith("catalog.jsonl") for f in failed)
    assert selected(failed) == {
        "brand": "AP",
        "category": "OP",
        "release_year": 2020,
        "measurements": [{"label": "Waist", "value": "70 cm"}],
    }
    assert "demo-scope" not in {f.evidence.ref for f in batch.fields}
    app.brand_scope = "all"
    all_brands = sample(app)
    assert all_brands.report["counts"]["imported"] == 4
    cn = selected(f for f in all_brands.fields if f.evidence.ref == "demo-scope")
    assert cn["original_price"] == {"amount": "399", "currency": "CNY", "type": "original"}


def test_replay_and_same_title_never_mix_versions(app):
    batch = sample(app)
    assert batch == sample(app)
    store = GraphStore(app)
    store.initialize()
    build = store.publish("demo", batch.entities, batch.edges, product_fields=batch.fields)
    assert store.publish("demo", batch.entities, batch.edges, product_fields=batch.fields) == build
    with store.read() as view:
        keys = view.by_alias("Strawberry Demo JSK")
        assert keys == ("lolibrary:demo-black", "lolibrary:demo-pink")
        pairs = set()
        for key in keys:
            fields = view.product_fields(key)
            values = selected(fields)
            assert "motif" not in values
            pairs.update((values["release_year"], color) for color in values["colors"])
            assert {edge.target for edge in view.edges(key)} == {"brand:ap", "category:jsk"}
            assert all(f.evidence.ref == view.entity(key).id for f in fields)
            assert all(f.evidence.source_kind == "third_party" for f in fields)
        assert pairs == {(2021, "Black"), (2024, "Pink"), (2024, "White")}
        assert (2021, "Pink") not in pairs
        assert "original_price" not in selected(view.product_fields(keys[1]))
        fields = view.product_fields(keys[0])
        price = next(f for f in fields if f.name == "original_price")
        assert price.raw == "¥12,300 JPY"
        assert price.parsed == {"type": "original", "amount": "12300", "currency": "JPY"}
        assert price.evidence.location == "details.jsonl[slug=demo-black].original_price"
        assert price.evidence.url == "https://lolibrary.org/items/demo-black"
        assert list(view.by_source("third_party", location=price.evidence.location)) == [
            (keys[0], price.evidence)
        ]
        assert len(selected(fields)["measurements"]) == 2
    assert not app.db_path.exists()


def test_field_evidence_is_transactional_and_affects_digest(app):
    batch = sample(app)
    store = GraphStore(app)
    store.initialize()
    first = batch.fields[0]
    build = store.publish("one", batch.entities, batch.edges, product_fields=[first])
    with pytest.raises(ValueError, match="已发布版本"):
        store.publish("one", batch.entities, batch.edges, product_fields=[replace(first, raw="changed")])
    with pytest.raises(ValueError, match="重复"):
        store.publish("two", batch.entities, batch.edges, product_fields=[first, first])
    with pytest.raises(ValueError, match="第三方档案"):
        store.publish(
            "bad",
            batch.entities,
            [],
            product_fields=[replace(first, evidence=kg.Evidence("own_content", "x", first.evidence.ref))],
        )
    with store.read() as view:
        assert view.build == build
        assert view.product_fields("lolibrary:demo-black") == (first,)
    store.publish("three", batch.entities, [])
    with store.read() as view:
        assert not view.product_fields("lolibrary:demo-black")


def test_damaged_input_and_duplicates_are_counted_separately(app):
    row = {"slug": "a", "brand": "AP"}
    good = {"slug": "b", "ok": True, "colors": ["Pink"]}
    write_rows(app, [row, row, dict(row, slug="b"), {}, 3], [good, dict(good, ok=1)])
    with path_for(app).open("a", encoding="utf-8") as stream:
        stream.write("{broken\n\n")
    report = import_lolibrary(app).report
    assert report["catalog"]["duplicate_rows"] == {"a": 1}
    assert report["details"]["duplicate_rows"] == {"b": 1}
    assert report["catalog"]["invalid_lines"] == {4: "invalid_slug", 5: "invalid_slug"}
    assert report["details"]["invalid_lines"] == {3: "invalid_json", 4: "blank"}
    assert report["details"]["ok_rows"] == 1
    assert report["quarantined"] == {"b": "duplicate_conflict"}
    assert report["imported"] == ["a"]
    assert "missing_detail" in report["warnings"]["a"]
    assert report["delta_from_624"]["intersection"] == -623


@pytest.mark.parametrize(
    "change,warning",
    [
        ({"ok": "true"}, "failed_detail"),
        ({"ok": 1}, "failed_detail"),
        ({"error": "timeout"}, "failed_detail"),
        ({"url": "https://lolibrary.org/items/b"}, "invalid_detail_reference"),
        ({"channel": "real"}, "invalid_detail_reference"),
    ],
)
def test_mismatched_or_unsuccessful_detail_cannot_supply_values(app, change, warning):
    detail = {"slug": "a", "ok": True, "colors": ["Pink"], **change}
    write_rows(app, [{"slug": "a", "brand": "AP", "colors": ["Black"]}], [detail])
    batch = import_lolibrary(app)
    assert warning in batch.report["warnings"]["a"]
    assert selected(batch.fields)["colors"] == ["Black"]
    assert all(f.raw != ["Pink"] for f in batch.fields)


def test_priority_conflicts_and_invalid_values(app):
    row = {
        "slug": "a",
        "brand": "AP",
        "colors": ["Black"],
        "original_price": "$12.50 USD",
        "product_number": "A / B",
        "measurements": {"Length": "90cm"},
        "motif": ["Cat"],
        "element": ["Ribbon"],
    }
    detail = {
        "slug": "a",
        "ok": True,
        "colors": [" Pink ", "Pink"],
        "original_price": "¥100",
        "product_number": "A",
        "measurements": [["Bust"]],
        "release_year": "not known",
    }
    write_rows(app, [row], [detail])
    batch = import_lolibrary(app)
    values = selected(batch.fields)
    assert values["colors"] == ["Pink"]
    assert values["product_number"] == "A / B"
    assert values["original_price"] == {"type": "original", "currency": "USD", "amount": "12.50"}
    assert values["measurements"] == [{"label": "Length", "value": "90cm"}]
    assert values["motif"] == ["motif:cat"] and "element" not in values
    assert "release_year" not in values
    assert {f.name for f in batch.fields if f.status == "invalid"} == {
        "original_price",
        "measurements",
        "release_year",
        "element",
    }
    assert {f.name for f in batch.fields if f.status == "conflict"} == {"colors", "product_number"}


def test_identity_conflicts_and_unsupported_sources_are_quarantined(app):
    base = {"brand": "AP", "category": "JSK", "release_year": 2021}
    rows = [dict(base, slug=k) for k in "abc"]
    rows.extend([{"slug": "d"}, {"slug": "e", "brand": "unknown"}, dict(base, slug="f", channel="web")])
    write_rows(
        app,
        rows,
        [
            {"slug": "a", "ok": True, "brand": "Baby"},
            {"slug": "b", "ok": True, "category": "OP"},
            {"slug": "c", "ok": True, "release_year": 2024},
        ],
    )
    batch = import_lolibrary(app)
    assert not batch.entities and not batch.fields and not batch.edges
    assert batch.report["quarantined"] == {
        "a": "brand_conflict",
        "b": "category_conflict",
        "c": "year_conflict",
        "d": "missing_brand",
        "e": "unknown_brand",
        "f": "invalid_catalog_reference",
    }
    assert batch.report["missing"]["brand"]["rate"] is None


def test_missing_input_stops_before_publish(app):
    with pytest.raises(FileNotFoundError):
        import_lolibrary(app)
    assert not app.graph_db_path.exists()
