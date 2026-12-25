"""Optional headless regression. Both fixture servers must already be running."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BLOG = "http://127.0.0.1:41783"
DASH = "http://127.0.0.1:41784"
LOCAL = "local-fixture-only"
BRIDGE = """window.AstrBotPluginView={
 async apiGet(ep,params={}){
   return (await fetch('/api/astrbot_plugin_alice_blog/'+ep+'?'+new URLSearchParams(params))).json()
 },
 async apiPost(ep,data){
   return (await fetch('/api/astrbot_plugin_alice_blog/'+ep,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})).json()
 }
};
"""
LOGO = Path(__file__).resolve().parents[1] / "logo.png"


def run(screens: Path | None):
    errors = []
    with sync_playwright() as runner:
        browser = runner.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent="AliceBlog-Local-UI-Tests",
            locale="zh-CN",
            viewport={"width": 1440, "height": 970},
        )
        ctx.add_init_script(BRIDGE)
        ctx.route(
            "**/*",
            lambda r: (
                r.continue_()
                if r.request.url.startswith((BLOG + "/", DASH + "/", "data:", "blob:"))
                else r.abort()
            ),
        )
        ctx.set_default_timeout(7000)
        ctx.on("page", lambda p: p.on("pageerror", lambda e: errors.append(str(e))))

        def api(path="banners", payload=None):
            res = ctx.request.fetch(
                BLOG + "/api/v1/" + path,
                method="GET" if payload is None else "PUT",
                headers={"Authorization": "Bearer " + LOCAL},
                data=payload,
            )
            assert res.ok, (res.status, res.text()[:120])
            return res.json()

        def reset():
            state = api()
            for device in ("desktop", "mobile"):
                if state[device]["items"] != state[device]["defaults"]:
                    api(
                        "banners/" + device,
                        {"action": "reset", "version": state[device]["version"]},
                    )

        def snap(p, name):
            if not screens:
                return
            screens.mkdir(parents=True, exist_ok=True)
            p.evaluate("document.fonts.ready")
            p.wait_for_timeout(350)
            p.locator(".carousel-editor").screenshot(
                path=screens / (name + ".png"), animations="disabled"
            )

        def click(key):
            panel.locator("[data-gallery=" + key + "]").click()

        def device(name):
            panel.locator("[data-device-choice=" + name + "]").click()
            expect(panel.locator(".cg")).to_have_attribute("data-device", name)

        def check(p):
            result = p.evaluate("""() => {
              const g=document.querySelector('.cg');
              const bad=Array.from(g.querySelectorAll('button')).filter(e=>e.scrollWidth>e.clientWidth+2);
              return [document.documentElement.scrollWidth-innerWidth,g.scrollWidth-g.clientWidth,bad.map(e=>e.innerText)];
            }""")
            assert result[0] <= 1 and result[1] <= 1 and not result[2], result
            for img in p.locator(".cg-screen img, .cg-thumb img").all():
                expect(img).to_have_js_property("complete", True)
                assert img.evaluate("e=>e.naturalWidth") > 0

        try:
            reset()
            orig = api()
            panel = ctx.new_page()
            panel.goto(DASH)
            panel.wait_for_selector(".ab-stats")
            panel.evaluate("document.documentElement.dataset.theme='light'")
            expect(panel.locator("html")).to_have_class(re.compile(r"\blight\b"))
            panel.click("#ab-btn-theme")
            panel.evaluate("document.documentElement.dataset.theme='light'")
            expect(panel.locator("html")).to_have_class(re.compile(r"\bdark\b"))
            panel.click('[aria-controls="desk-colors"]')
            panel.click('[data-color="345"]')
            expect(panel.locator("#desk-colors output")).to_have_text("345°")
            panel.click("[data-auto]")
            expect(panel.locator("html")).to_have_class(re.compile(r"\blight\b"))
            expect(panel.locator("#desk-colors output")).to_have_text("265°")
            panel.click('[data-color="318"]')
            panel.keyboard.press("Escape")
            expect(panel.locator("#desk-colors")).not_to_be_visible()
            panel.evaluate("document.documentElement.dataset.theme='dark'")
            expect(panel.locator("#desk-colors output")).to_have_text("345°")
            panel.click('[aria-controls="desk-colors"]')
            panel.click("[data-reset]")
            panel.keyboard.press("Escape")
            panel.click("#open-carousel")
            print(
                "PASS follow AstrBot, override, adjust day/night separately and open the carousel from the overview"
            )
            expect(panel.locator(".cg-thumb")).to_have_count(4)
            for w in [1440, 1024, 768, 390, 320]:
                panel.set_viewport_size({"width": w, "height": 920})
                for name in ("desktop", "mobile"):
                    device(name)
                    check(panel)
                    if w in (390, 1440):
                        snap(panel, "carousel-" + name + "-" + str(w))
            print("PASS plugin responsive panel, both sets and previews")
            panel.set_viewport_size({"width": 1280, "height": 900})
            device("desktop")
            panel.fill("#s-home_subtitles", "不要丢失其他设置")
            click("add")
            panel.fill("#cg-url", "not an image")
            panel.click("[data-apply]")
            expect(panel.locator("#ab-toast")).to_contain_text("有效")
            panel.fill("#cg-url", "/assets/banner-d4.webp?new")
            panel.click("[data-apply]")
            expect(panel.locator(".cg-thumb")).to_have_count(5)
            click("left")
            expect(panel.locator(".cg-address")).to_contain_text("?new")
            click("replace")
            panel.locator("#cg-file").set_input_files(LOGO)
            panel.wait_for_function(
                "document.querySelector('.cg-screen img')?.src.startsWith('blob:')"
            )
            panel.click("[data-apply]")
            expect(panel.locator(".cg-address")).to_contain_text("?fixture")
            device("mobile")
            panel.locator("[data-thumb='1']").click()
            click("delete")
            panel.click("#m-cancel")
            expect(panel.locator(".cg-thumb")).to_have_count(4)
            click("delete")
            panel.click("#m-ok")
            expect(panel.locator(".cg-thumb")).to_have_count(3)
            click("undo")
            expect(panel.locator(".cg-thumb")).to_have_count(4)
            click("right")
            click("save")
            expect(panel.locator(".cg-state")).to_have_text("已同步")
            state = api()
            assert state["desktop"] == orig["desktop"]
            assert state["mobile"]["items"][1] == orig["mobile"]["items"][2]
            device("desktop")
            expect(panel.locator(".cg-thumb")).to_have_count(5)
            click("save")
            expect(panel.locator(".cg-state")).to_have_text("已同步")
            assert api()["desktop"]["items"][3].endswith("?fixture")
            panel.click('[data-tab="overview"]')
            panel.click("#m-cancel")
            expect(panel.locator("#s-home_subtitles")).to_have_value("不要丢失其他设置")
            print(
                "PASS add, file upload stub, replace, reorder, delete, cancel, undo, save and unsaved edits"
            )
            admin = ctx.new_page()
            admin.goto(BLOG + "/admin")
            admin.fill("#key-input", LOCAL)
            admin.keyboard.press("Enter")
            admin.wait_for_selector(".stat")
            admin.click('[data-jump="settings"]')
            admin.wait_for_selector(".cg")
            expect(admin.locator(".cg-thumb")).to_have_count(5)
            check(admin)
            admin.click("[data-gallery=right]")
            admin.click("[data-gallery=save]")
            expect(admin.locator(".cg-state")).to_have_text("已同步")
            click("right")
            click("save")
            expect(panel.locator("#ab-toast")).to_contain_text("其他地方")
            expect(panel.locator(".cg-state")).to_have_text("有未保存的修改")
            click("reload")
            panel.click("#m-ok")
            expect(panel.locator(".cg-state")).to_have_text("已同步")
            assert api()["desktop"]["items"][0].endswith("banner-d2.webp")
            click("reset")
            panel.click("#m-ok")
            click("save")
            expect(panel.locator(".cg-state")).to_have_text("已同步")
            assert api()["desktop"] == orig["desktop"]
            print("PASS blog admin and plugin conflict protection, reload and restore")
            device("mobile")
            for count in range(3, -1, -1):
                click("delete")
                panel.click("#m-ok")
                expect(panel.locator(".cg-thumb")).to_have_count(count)
            click("save")
            expect(panel.locator(".cg-state")).to_have_text("已同步")
            page = ctx.new_page()
            page.set_viewport_size({"width": 390, "height": 844})
            page.goto(BLOG)
            expect(page.locator(".hero")).to_have_class(re.compile("art-free"))
            expect(page.locator("[data-next]")).not_to_be_visible()
            page.set_viewport_size({"width": 1440, "height": 935})
            expect(page.locator("[data-next]")).to_be_visible()
            expect(page.locator(".hero-slide.current img")).to_have_attribute(
                "src", re.compile("banner-d1.webp$")
            )
            page.click("[data-next]")
            expect(page.locator("[data-slide-position]")).to_have_text("2 / 4")
            page.set_viewport_size({"width": 390, "height": 844})
            expect(page.locator(".hero-slide.current img")).to_have_attribute(
                "src", re.compile("^data:")
            )
            expect(page.locator("[data-next]")).not_to_be_visible()
            print(
                "PASS remove last image, empty theme, switch breakpoints, no cross-device leakage"
            )
            assert not errors, errors
        finally:
            reset()
            ctx.close()
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--screens", type=Path)
    run(parser.parse_args().screens)
