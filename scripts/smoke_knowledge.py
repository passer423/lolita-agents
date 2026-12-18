"""KG-008：用独立账号库和本机已发布的 JP 图谱副本运行 Edge 交互验收。"""

import argparse
import secrets
import socket
import sqlite3
import sys
import threading
import time
import traceback
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@contextmanager
def server(folder):
    from app.config import settings

    source = settings.graph_db_path.resolve().as_uri() + "?mode=ro"
    settings.data_dir = folder
    settings.warmup_on_start = False
    settings.queue_mode = "inline"
    settings.llm_api_key = ""
    settings.graph_db_path.parent.mkdir(parents=True)
    with (
        closing(sqlite3.connect(source, uri=True)) as src,
        closing(sqlite3.connect(settings.graph_db_path)) as dst,
    ):
        src.backup(dst)

    from app.main import app

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        runner = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=runner.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 15
            while not runner.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("未能启动本机服务")
                time.sleep(0.05)
            print("隔离数据库与 Uvicorn 已就绪")
            yield "http://127.0.0.1:" + str(sock.getsockname()[1])
        finally:
            runner.should_exit = True
            thread.join(timeout=10)


def login(page):
    user = "kg_" + secrets.token_hex(5)
    password = secrets.token_urlsafe(18)
    for mode in ("register", "login"):
        page.goto("/")
        page.locator(f'[data-auth-mode="{mode}"]').click()
        page.fill("#auth-user", user)
        page.fill("#auth-pass", password)
        with page.expect_response("**/api/auth/" + mode) as response:
            page.click("#auth-submit")
        assert response.value.ok
        print(mode, response.value.status)
        if mode == "register":
            assert page.request.post("/api/auth/logout").ok
    page.click('a[href="/knowledge.html"]')
    expect(page.locator("#detail h2")).to_have_text("裙撑")


def submit(page, text):
    page.fill("input", text)
    page.press("input", "Enter")


def snapshot(page, folder, name):
    page.evaluate("window.scrollTo(0, 0)")
    bottom = page.evaluate("""() => {
      const result = document.querySelector('#result')
      return result.hidden ? innerHeight : document.querySelector('.workspace').getBoundingClientRect().bottom
    }""")
    page.screenshot(
        path=folder / f"{page.viewport_size['width']}-{name}.png",
        clip={"x": 0, "y": 0, "width": page.viewport_size["width"], "height": int(bottom) + 16},
        full_page=True,
    )
    print("截图", name)


def check_graph(page, expected):
    nodes = page.locator(".node").evaluate_all("ns => ns.map(n => n.dataset.node)")
    if not expected.get("slug"):
        assert nodes == [n["id"] for n in expected["nodes"]]
        assert nodes == page.locator("#list [data-node]").evaluate_all("ns => ns.map(n => n.dataset.node)")
        edges = [[e["source"], e["label"], e["target"]] for e in expected["edges"]]
    else:
        root = "lolibrary:" + expected["slug"]
        assert nodes[0] == root and page.get_attribute("#list .current", "data-slug") == expected["slug"]
        edges = [p["path"] for p in expected["paths"] if p["evidence"]]
        assert page.locator(".node").all_text_contents() == [expected["title"], *[e[2] for e in edges]]
        edges = [[s, label, node] for (s, label, _), node in zip(edges, nodes[1:], strict=True)]
    drawn = page.locator("#lines path").evaluate_all(
        "es => es.map(({dataset: d}) => [d.source, d.label, d.target])"
    )
    listed = page.locator("#list .row").evaluate_all(
        """es => es.map(e => [e.dataset.source, e.querySelector('span').textContent.slice(2,-2), e.dataset.target])"""
    )
    assert sorted(drawn) == sorted(listed) == sorted(edges)
    assert sorted(page.locator("#lines text").all_text_contents()) == sorted(e[1] for e in edges)
    check_layout(page)


def check_layout(page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.locator(".node").evaluate_all("""ns => {
      const boxes = ns.map(n => n.getBoundingClientRect())
      return boxes.every((a,i) => boxes.slice(i+1).every(b => a.right <= b.left || b.right <= a.left ||
          a.bottom <= b.top || b.bottom <= a.top))
    }""")


def drag(page, x, y, dx, dy):
    if page.viewport_size["width"] == 390:
        session = page.context.new_cdp_session(page)
        for step in range(6):
            point = {"x": x + dx * step / 5, "y": y + dy * step / 5}
            session.send(
                "Input.dispatchTouchEvent",
                {"type": "touchMove" if step else "touchStart", "touchPoints": [point]},
            )
            page.evaluate("new Promise(requestAnimationFrame)")
        session.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        session.detach()
    else:
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + dx, y + dy, steps=5)
        page.mouse.up()


def check_canvas(page):
    node = page.locator('.node[data-node="aline"]')
    line = page.locator('#lines path[data-target="aline"]')
    before = node.bounding_box()
    shape = line.get_attribute("d")
    drag(page, before["x"] + 48, before["y"] + 22, -12, 18)
    expect(page.locator("#detail h2")).to_have_text("裙撑")
    assert node.bounding_box()["y"] > before["y"] + 10
    assert line.get_attribute("d") != shape
    check_layout(page)
    node.press("Shift+ArrowUp")
    assert abs(node.bounding_box()["y"] - before["y"] - 8) < 2
    page.click("#reset")
    assert line.get_attribute("d") == shape
    port = page.locator("#port")
    box = port.bounding_box()
    left = port.evaluate("p => p.scrollLeft")
    drag(page, box["x"] + 20, box["y"] + 16, 40, 20)
    assert port.evaluate("p => p.scrollLeft") < left - 25
    page.click("#reset")
    assert port.evaluate("p => p.scrollLeft") == left
    print("节点拖动、连线跟随、键盘移动、画布平移及复位通过")


def real_cases(page, folder):
    def graph(q, depth=1):
        response = page.request.get("/api/kb/graph", params={"q": q, "depth": depth})
        assert response.ok
        return response.json()

    login(page)
    one = graph("裙撑")
    assert one["version"]
    print("KG", one["version"])
    check_graph(page, one)
    snapshot(page, folder, "terms")
    check_canvas(page)
    page.click('#depth [data-depth="2"]')
    expect(page.locator("#lines path")).to_have_count(12)
    check_graph(page, graph("裙撑", 2))
    page.click("#detail summary")
    expect(page.locator("#detail details small")).to_have_text(one["version"])
    snapshot(page, folder, "two")
    page.select_option("#route", label="裙撑 → 易混淆 → 内搭衬裙 → 对比 → 外搭罩裙")
    expect(page.locator("#lines path.lit")).to_have_count(2)
    expect(page.locator("#list .row.lit")).to_have_count(2)
    expect(page.locator(".node.lit")).to_have_count(3)
    if page.viewport_size["width"] == 390:
        page.click("#minus")
        page.click("#minus")
    snapshot(page, folder, "highlight")
    page.select_option("#route", "")
    page.click("#reset")
    page.click("#plus")
    expect(page.locator("#reset")).to_have_text("125%")
    check_layout(page)
    page.click("#reset")
    page.click("#minus")
    expect(page.locator("#reset")).to_have_text("75%")
    page.click("#reset")
    page.select_option("#relation", "类型")
    expect(page.locator("#lines path")).to_have_count(2)
    expect(page.locator("#list .row")).to_have_count(2)
    snapshot(page, folder, "filtered")
    page.locator('.node[data-node="aline"]').press("Enter")
    expect(page.locator("#detail h2")).to_have_text("A字撑")
    check_graph(page, graph("A字撑", 2))
    snapshot(page, folder, "aline")
    page.click('.node[data-node="bell"]')
    expect(page.locator("#detail h2")).to_have_text("钟形撑")
    page.click("#back")
    expect(page.locator("#detail h2")).to_have_text("A字撑")
    page.click("#back")
    expect(page.locator("#relation")).to_have_value("类型")
    expect(page.locator("#lines path")).to_have_count(2)
    page.click('#depth [data-depth="0"]')
    expect(page.locator(".node")).to_have_count(1)
    expect(page.locator("#lines path")).to_have_count(0)
    page.click("#browse")
    page.locator("#all").get_by_role("button", name="JSK", exact=True).click()
    expect(page.locator("#detail h2")).to_have_text("JSK")
    page.locator("#samples").get_by_text("AP 粉色 JSK", exact=True).click()
    expect(page.locator("#list [data-slug]")).to_have_count(3)
    items = graph("AP 粉色 JSK")["items"]
    assert [i["slug"] for i in items] == page.locator("#list [data-slug]").evaluate_all(
        "cards => cards.map(c => c.dataset.slug)"
    )
    for item in items:
        page.select_option("#record", item["slug"])
        check_graph(page, item)
    page.select_option("#year", "2021")
    (item,) = graph("AP 2021年粉色 JSK")["items"]
    expect(page.locator("#list [data-slug]")).to_have_count(1)
    check_graph(page, item)
    snapshot(page, folder, "pink")
    page.select_option("#relation", "配色")
    page.locator(".node").get_by_text("Pink", exact=True).click()
    expect(page.locator("#detail")).to_contain_text("details.jsonl")
    page.click("#back")
    expect(page.locator("#detail h2")).to_have_text(item["title"])
    expect(page.locator("#year")).to_have_value("2021")
    submit(page, "AP 1998年粉色 JSK")
    expect(page.locator("#status")).to_contain_text("0 条")
    expect(page.locator(".node")).to_have_count(0)
    snapshot(page, folder, "empty")
    submit(page, "AP 2025-2021年粉色 JSK")
    expect(page.locator("#status")).to_contain_text("年份范围起点")
    assert page.request.post("/api/auth/logout").ok
    submit(page, "裙撑")
    expect(page.locator("#status a")).to_have_attribute("href", "/")
    expect(page.locator("#back")).to_be_disabled()
    expect(page.locator("#list")).to_be_empty()
    snapshot(page, folder, "expired")
    page.click("#status a")
    expect(page.locator("#auth-user")).to_be_visible()
    print("真实账号、图谱、档案、筛选、布局、会话失效通过")


def simulated_cases(page, folder):
    # Isolate artificial responses from the authenticated cases. Ignore abort to force an out-of-order return.
    page.add_init_script("""(() => {
      const original = window.fetch
      window.fetch = (url, options) => {
        if (String(url).includes('q=slow')) return new Promise(resolve => {
          window.finishOld = () => resolve(new Response('{}', {status: 401}))
        })
        return original(url, options)
      }
    })()""")
    multi = {
        "nodes": [{"id": "x", "name": "甲", "depth": 0}, {"id": "y", "name": "乙", "depth": 1}],
        "edges": [
            {"source": "x", "label": "相关", "target": "y"},
            {"source": "x", "label": "对比", "target": "y"},
            {"source": "y", "label": "对比", "target": "x"},
        ],
    }
    missing = {
        "items": [
            {
                "slug": "sample",
                "title": "Sample " + "LongTitle" * 18,
                "year": "",
                "colors": [],
                "brand": "Sample",
                "category": "JSK",
                "paths": [
                    {"path": ["lolibrary:sample", "发售年份", "未知"], "evidence": []},
                    {"path": ["lolibrary:sample", "配色", "Pink"], "evidence": []},
                ],
            }
        ],
        "truncated": True,
        "total": 2,
    }

    def respond(route):
        url = route.request.url
        if "q=error" in url:
            route.fulfill(status=503, json={"detail": "快照不可用"})
        else:
            route.fulfill(json=missing if "q=missing" in url else multi)

    page.route("**/api/kb/graph?*", respond)
    page.goto("/knowledge.html")
    expect(page.locator("#lines path")).to_have_count(3)
    check_graph(page, multi)
    assert len(set(page.locator("#lines path").evaluate_all("ps => ps.map(p => p.getAttribute('d'))"))) == 3
    page.select_option("#route", label="甲 → 对比 → 乙")
    expect(page.locator("#lines path.lit")).to_have_count(1)
    expect(page.locator("#lines path.lit")).to_have_attribute("data-source", "x")
    expect(page.locator("#lines path.lit")).to_have_attribute("data-label", "对比")
    submit(page, "slow")
    assert page.evaluate("typeof window.finishOld") == "function"
    submit(page, "missing")
    expect(page.locator("#status")).to_contain_text("截断")
    page.evaluate("window.finishOld()")
    expect(page.locator("#status")).to_contain_text("年份未知")
    expect(page.locator("#status")).to_contain_text("缺少可核验来源")
    expect(page.locator("#lines path")).to_have_count(0)
    check_layout(page)
    snapshot(page, folder, "mock")
    submit(page, "error")
    expect(page.locator("#status")).to_contain_text("快照不可用")
    expect(page.locator("#status button")).to_have_text("重试")
    snapshot(page, folder, "error")
    print("模拟多重边、乱序、长标题、截断、未知、缺证及 503 通过")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="新建截图目录")
    folder = parser.parse_args().output.resolve()
    folder.mkdir(parents=True)
    with TemporaryDirectory(dir=folder) as tmp, server(Path(tmp)) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        print("Microsoft Edge", browser.version)
        for width in (1440, 390):
            mobile = width == 390
            for cases in (real_cases, simulated_cases):
                print(width, cases.__name__)
                errors = []
                page = browser.new_page(
                    base_url=url,
                    viewport={"width": width, "height": 844 if mobile else 960},
                    is_mobile=mobile,
                    has_touch=mobile,
                )
                page.on("pageerror", lambda error, log=errors: log.append(error.stack))
                page.on("response", lambda response: print(response.status, response.url.split("?")[0]))
                try:
                    cases(page, folder)
                    assert not errors, errors
                except Exception:
                    print("浏览器异常", errors, file=sys.stderr)
                    try:
                        page.screenshot(
                            path=folder / f"{width}-{cases.__name__}-failure.png",
                            full_page=True,
                            mask=[page.locator("#auth-user, #auth-pass")],
                        )
                    except Exception:
                        traceback.print_exc()
                    raise
                page.close()
            print(width, "通过")
        browser.close()


if __name__ == "__main__":
    main()
