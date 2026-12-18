"""商品清单语法与同一来源记录上的条件求交。"""

import re
from collections import defaultdict
from dataclasses import asdict

from app.agent import kg
from app.agent.knowledge import CATEGORIES, COLORS

_CATEGORY = r"(?<![a-z])(?:jsk|op|sk|skirt)(?![a-z])|半身裙"
_YEAR = r"(?<!\d)((?:19|20)\d{2})(?!\d)"
_RANGE = re.compile(_YEAR + r"(?:\s*年?\s*[-~–—至到]\s*" + _YEAR + r")?")
_LIST = r"哪些|列出|筛选|查询|清单|档案|图案|主题|配色|货号|款式|原价|有哪些"
_FILLER = re.compile(
    r"[\s,、/?。+]+|\b(?:and|or)\b|请问|分别|或者|以及|和|或|与|且|的|家|在|中|年|推出|发售|有|哪些|提供|配色|款式|列出|查询|筛选|清单|档案|吗"
)
_NUM = r"([a-z0-9]+(?:[-_][a-z0-9]+)+)"
_LABELS = {
    "brand": "记录品牌",
    "category": "记录品类",
    "year": "发售年份",
    "color": "配色",
    "motif": "主题",
    "product_number": "货号",
    "original_price": "原价",
    "conflict": "冲突货号",
}


class Unsupported(ValueError):
    """可直接展示给用户的查询错误，不携带原始输入或路径。"""


def _pattern(choices):
    return r"(?<![a-z])(?:" + "|".join(map(re.escape, sorted(choices, key=len, reverse=True))) + r")(?![a-z])"


def _brands(app):
    from app.agent.dress import load_brands

    return list(map(kg.brand_entity, load_brands(app)))


def is_list(text, app):
    """只分流清单意图。保留具名裙档案、穿搭和定义问题。"""
    q = kg.alias_key(text)
    category = re.search(_CATEGORY, q)
    year = re.search(_YEAR, q)
    if not category and not year and not re.search(r"货号|筛选|清单|色", q):
        return False
    aliases = kg.alias_index(_brands(app))
    rest = re.sub(_pattern(aliases), " ", q) if aliases else q
    brand = rest != q
    if not category:
        return bool(
            brand
            and (
                re.search(_LIST, rest)
                or any(c in rest for c in COLORS)
                or year
                and not _FILLER.sub("", re.sub(_RANGE, "", rest))
            )
        )
    if year and ("色" in rest or brand and re.search(r"[-~–—至到]", rest)):
        return True
    if re.search(r"怎么洗|掉色|上身效果|怎么搭配|有什么区别|是什么|什么意思", rest) and not re.search(
        _LIST, rest
    ):
        return False
    if re.search(r"筛选|列出|清单|货号|图案|面料|风格|元素|主题|限定", rest):
        return True
    if not brand and not year and "色" not in rest:
        return False
    if re.search(_LIST + r"|色|或|、|,|至|到|~|\b(?:or|and)\b", rest):
        return True
    # 具名外文系列仍由档案通道处理。连续两个英文词且至少一个不属于配色词表。
    tail = re.sub(_CATEGORY, " ", rest)
    colors = {v.lower() for v in COLORS.values()}
    phrase = re.search(r"\b[a-z]+(?:\s+[a-z]+)+\b", tail)
    if phrase and set(phrase[0].split()) - colors:
        # 具名档案的身份提问中，标题本身可含颜色词。清单修饰语不明确时交给严格解析。
        return bool(colors.intersection(phrase[0].split()) and not re.search(r"是.+吗|再版", tail))
    if year or re.search(_pattern(colors), rest):
        return True
    return brand and not re.search(r"多少钱|怎么|现货|上身|再贩|洗护", tail)


def parse(text, entities):
    """先消费有固定句法的条件，再对全部剩余文本作白名单检查。"""
    rest = kg.alias_key(text)
    values = defaultdict(list)

    def take(field, pattern, convert):
        def consume(match):
            value = convert(match)
            if value not in values[field]:
                values[field].append(value)
            return " "

        return re.sub(pattern, consume, rest)

    rest = take("conflict", r"货号冲突且目录货号为\s*" + _NUM, lambda m: m[1].upper())
    rest = take("product_number", r"货号\s*(?:为)?\s*" + _NUM, lambda m: m[1].upper())
    rest = take("product_number", _NUM + r"\s*货号", lambda m: m[1].upper())
    if "conflict" in values:
        if "product_number" in values:
            raise Unsupported("不能混合目录冲突查询与普通货号查询。")
        values["product_number"] = values.pop("conflict")
        values["conflict"] = [True]
    if "product_number" in values:
        rest = rest.replace("年份", "")
    rest = take("original_price", r"原价为\s*(\d+)\s*日元", lambda m: "JPY " + m[1])

    def year(match):
        start, end = match.groups()
        if end and int(end) < int(start):
            raise Unsupported("年份范围起点不能晚于终点。")
        return f"{start}-{end}" if end else start

    rest = take("year", _RANGE, year)
    brands = {n.key: n.name for n in entities if n.kind == "brand"}
    aliases = kg.alias_index(n for n in entities if n.kind == "brand")
    choices = {
        "brand": {a: brands[keys[0]] for a, keys in aliases.items() if len(keys) == 1},
        "category": {**{k.lower(): v for k, v in CATEGORIES.items()}, "skirt": "Skirt"},
        "color": {**COLORS, **{v.lower(): v for v in COLORS.values()}},
    }
    for field, lookup in choices.items():
        if lookup:
            rest = take(field, _pattern(lookup), lambda m, d=lookup: d[m[0]])
    if "图案" in rest or "主题" in rest:
        vocab = kg.alias_index(n for n in entities if n.kind in {"motif", "style", "element", "fabric"})
        motifs = {a: keys[0] for a, keys in vocab.items() if len(keys) == 1 and keys[0].startswith("motif:")}
        if motifs:
            rest = take("motif", "(" + _pattern(motifs) + r")\s*(?:图案|主题)", lambda m: motifs[m[1]])
    if "brand" not in values or "category" not in values or _FILLER.sub("", rest):
        raise Unsupported("条件未完整识别。请指定已收录的品牌和 JSK、OP 或 SK，检查年份、配色及其他限制。")
    return {k: v[0] if len(v) == 1 else v for k, v in values.items()}


def _matches(field, wanted, actual):
    if not actual:
        return False
    options = wanted if isinstance(wanted, list) else [wanted]
    if field == "year":
        return any(y[:4] <= actual <= y[-4:] for y in options)
    if field == "conflict":
        return True
    return any(v in options for v in (actual if isinstance(actual, list) else [actual]))


def select(data, filters):
    nodes = {n.key: n for n in data.entities if n.evidence.review != "rejected"}
    brands = {
        e.source: nodes[e.target].name
        for e in data.edges
        if e.label == "记录品牌" and e.evidence.review != "rejected" and e.target in nodes
    }
    records = defaultdict(dict)
    for f in data.fields:
        if f.evidence.review == "rejected":
            continue
        if f.status == "selected":
            records[f.evidence.ref][f.name] = f
        elif f.status == "conflict" and f.name == "product_number":
            records[f.evidence.ref]["conflict"] = f
    result = []
    for slug, fields in sorted(records.items()):
        key = "lolibrary:" + slug
        if key not in nodes or key not in brands:
            continue
        node = nodes[key]
        raw = {k: f.parsed for k, f in fields.items()}
        price = raw.get("original_price")
        facts = {
            "brand": brands[key],
            "category": raw.get("category"),
            "year": str(raw.get("release_year", "")),
            "color": raw.get("colors", []),
            "motif": raw.get("motif"),
            "product_number": raw.get("product_number"),
            "original_price": f"{price['currency']} {price['amount']}" if price else None,
            "conflict": raw.get("conflict"),
        }
        if not all(_matches(k, v, facts[k]) for k, v in filters.items()):
            continue
        paths = []
        for field, label in _LABELS.items():
            if field not in ("brand", "category", "year", "color") and field not in filters:
                continue
            name = {"year": "release_year", "color": "colors"}.get(field, field)
            value = facts[field] or "未知"
            for part in value if isinstance(value, list) else [value]:
                paths.append(
                    {
                        "path": [key, label, part],
                        "evidence": [asdict(fields[name].evidence)] if name in fields else [],
                    }
                )
        result.append(
            {
                "slug": slug,
                "title": node.name or slug,
                "url": node.evidence.url or "",
                "brand": facts["brand"],
                "category": facts["category"],
                "year": facts["year"],
                "colors": facts["color"],
                "paths": paths,
                "evidence": asdict(node.evidence),
            }
        )
    return result
