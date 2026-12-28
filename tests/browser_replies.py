"""Run against the two local fixtures. No access to a production site or model."""

from __future__ import annotations

import argparse
from pathlib import Path
from uuid import uuid4

from browser_carousel import BLOG, BRIDGE, DASH
from playwright.sync_api import expect, sync_playwright


def run(screens: Path | None):
    assert BLOG == "http://127.0.0.1:41783" and DASH == "http://127.0.0.1:41784"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(
            locale="zh-CN",
            timezone_id="America/Chicago",
            viewport={"width": 1440, "height": 950},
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
        errors = []
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        prefix = DASH + "/api/astrbot_plugin_alice_blog/replies/"
        stream = BLOG + "/api/public/posts/tea-0/comments"
        loc = page.locator
        click = page.click

        def status():
            return ctx.request.get(prefix + "status").json()["data"]

        def configure(**values):
            res = ctx.request.post(
                prefix + "config",
                data={"settings": values, "revision": status()["revision"]},
            )
            assert res.ok, res.text()

        def add(text):
            res = ctx.request.post(
                stream, data={"author_name": "茶客" + uuid4().hex[:5], "content": text}
            )
            assert res.ok
            return res.json()["id"]

        def check():
            assert ctx.request.post(DASH + "/_fixture/check-letters").ok

        def written(cid):
            return [
                x["content"]
                for x in ctx.request.get(stream).json()["comments"]
                if x["is_admin"] and x["parent_id"] == cid
            ]

        def shot(name, full=False):
            if screens:
                screens.mkdir(parents=True, exist_ok=True)
                page.evaluate("document.fonts.ready")
                page.evaluate("scrollTo(0,0)")
                page.wait_for_timeout(180)
                page.screenshot(path=str(screens / (name + ".png")), full_page=full)

        def assert_layout(width):
            page.set_viewport_size(
                {"width": width, "height": 844 if width < 700 else 970}
            )
            page.wait_for_timeout(120)
            errors = page.evaluate("""() => {
             const nodes=Array.from(document.querySelectorAll('.desk-controls button, .desk-words, .letters button, .letter-field, .letters-nav, .letter-answer, .letter-main, .ab-tab'));
             const bad=nodes.filter(x=>x.offsetWidth && x.scrollWidth>x.clientWidth+2);
             return [document.documentElement.scrollWidth-window.innerWidth, bad.map(x=>[x.id||x.className,x.innerText.slice(0,20),x.scrollWidth-x.clientWidth])];
            }""")
            assert errors[0] <= 1 and not errors[1], (width, errors)

        def mode(value):
            loc("input[name=mode][value=" + value + "]").check()
            click("#reply-save")

        try:
            configure(mode="off")
            old = add("十二月还有热可可吗？")
            page.goto(DASH)
            click("#open-letters")
            expect(loc("#reply-mode")).to_have_attribute("data-state", "off")
            click("#btn-fx")
            expect(loc("#btn-fx")).to_have_attribute("aria-pressed", "false")
            click("#reply-settings")
            expect(loc("[name=persona] option:checked")).to_contain_text("妹妹爱丽丝")
            page.fill("[name=notes]", "第一杯可可留给小熊。")
            click(".letter-sampler summary")
            page.fill("#reply-sample", "窗边还有空位吗？")
            page.press("#reply-sample", "Enter")
            expect(loc("#reply-result")).to_contain_text("奶泡")
            assert status()["settings"]["notes"] == "" and written(old) == []
            click("#reply-settings")
            click("#reply-refresh")
            click("#reply-settings")
            expect(loc("[name=notes]")).to_have_value("第一杯可可留给小熊。")
            click("#reply-cancel")
            click("#reply-settings")
            expect(loc("[name=notes]")).to_have_value("")
            print("PASS preview, cancel and collapse preserve the right settings")
            page.fill("[name=style]", "别用相同开场。")
            click("#reply-settings")
            configure(daily=8)
            click("#reply-refresh")
            expect(loc("#reply-note")).to_contain_text("已在其他页面更改")
            click("#reply-settings")
            click("#reply-save")
            expect(loc("#ab-toast")).to_contain_text("配置已在别处修改")
            expect(loc("[name=style]")).to_have_value("别用相同开场。")
            click("#reply-cancel")
            expect(loc("#reply-note")).to_be_hidden()
            click("#reply-settings")
            expect(loc("input[name=daily]")).to_have_value("8")
            page.fill("[name=daily]", "30")
            mode("auto")
            click("#m-cancel")
            assert status()["settings"]["mode"] == "off"
            click("#reply-save")
            click("#m-ok")
            expect(loc("#reply-mode")).to_have_attribute("data-state", "auto")
            assert status()["state"]["cursor"] == old
            expect(loc("#comment-1 time")).to_have_text("2026-12-24 23:58")
            expect(loc("#comment-1 .letter-meta")).to_contain_text("仅手动")
            expect(loc("#comment-1 [data-skip]")).to_have_count(0)
            print(
                "PASS post and reply times use Beijing even in a different system timezone"
            )
            print("PASS conflicting edits, publication consent and first-run cursor")
            click("#reply-settings")
            for width in (
                320,
                360,
                375,
                390,
                412,
                480,
                560,
                600,
                660,
                661,
                720,
                768,
                820,
                840,
                1024,
                1061,
                1100,
                1280,
                1440,
            ):
                assert_layout(width)
            expect(loc("#ab-toast")).to_be_hidden(timeout=8000)
            shot("auto-settings", True)
            page.set_viewport_size({"width": 390, "height": 844})
            shot("auto-mobile-settings", True)
            click("#reply-cancel")
            shot("auto-mobile")
            click("#ab-btn-theme")
            expect(loc("[data-mirror]")).to_be_hidden()
            shot("auto-mobile-light")
            click("#ab-btn-theme")
            click("[data-mirror]")
            expect(loc("#desk")).to_have_attribute("data-act", "3")
            shot("auto-mobile-ink")
            page.keyboard.press("Escape")
            expect(loc("#desk")).to_have_attribute("data-act", "0")
            page.set_viewport_size({"width": 1440, "height": 950})
            shot("auto-desktop")
            click("#ab-btn-theme")
            shot("auto-day")
            click("#ab-btn-theme")
            print("PASS 19 responsive widths and reversible day/night/ink scenes")
            newer = add("今天新来的朋友也能坐下吗？")
            check()
            check()
            assert not written(old) and len(written(newer)) == 1
            click("#reply-refresh")
            expect(loc("#comment-" + str(newer))).to_contain_text("已回复")
            click("#reply-settings")
            mode("draft")
            expect(loc("#reply-mode")).to_have_attribute("data-state", "draft")
            a = add("可以不要糖吗？")
            b = add("有一点想念以前的味道。")
            check()
            click("#reply-refresh")
            expect(loc("#reply-count")).to_contain_text("2")
            click("[data-pane=drafts]")
            for cid in [a, b]:
                click('[data-check="' + str(cid) + '"]')
                expect(loc("#irt-" + str(cid))).to_have_value(
                    "那就给你留一杯热可可，奶泡也一起留着。"
                )
                page.fill("#irt-" + str(cid), "写给第" + str(cid) + "位客人。")
            click("[data-pane=recent]")
            click("#m-cancel")
            click('[data-irsend="' + str(a) + '"]')
            click("#m-ok")
            expect(loc("#reply-count")).to_contain_text("1")
            assert written(a) == ["写给第" + str(a) + "位客人。"]
            expect(loc("#irt-" + str(b))).to_have_value("写给第" + str(b) + "位客人。")
            click('[data-skip="' + str(b) + '"]')
            click("#m-ok")
            expect(loc("#reply-count")).to_have_text("")
            assert not written(b)
            click("[data-pane=recent]")
            expect(loc(".letter-log")).to_contain_text("手动回复")
            expect(loc(".letter-log")).to_contain_text("已跳过")
            expect(loc(".letter-log")).to_contain_text("启用时间")
            expect(loc(".letter-log")).to_contain_text("北京时间")
            print(
                "PASS auto on new comments only, draft editing, skip, records and unsaved drafts"
            )
            click("#reply-settings")
            mode("off")
            expect(loc("#reply-mode")).to_have_attribute("data-state", "off")
            c = add('这封信里有 <span>小小的标记</span> & "星星"')
            d = add("收到另一封来信了吗？")
            click("[data-pane=inbox]")
            click("#c-unread")
            expect(loc("#comment-" + str(c) + " .letter-body")).to_contain_text(
                "<span>小小的标记</span>"
            )
            assert not loc("#comment-" + str(c) + " .letter-body span").count()
            n = int(loc("#ab-unread-dot").text_content())
            for cid in [c, d]:
                click('[data-open-ir="' + str(cid) + '"]')
                page.fill("#irt-" + str(cid), "留给你，" + str(cid))
            click('[data-irsend="' + str(c) + '"]')
            click("#m-ok")
            expect(loc("#ab-unread-dot")).to_have_text(str(n - 1))
            expect(loc("#irt-" + str(d))).to_have_value("留给你，" + str(d))
            click("[data-tab=posts]")
            click("#m-cancel")
            click('[data-ircancel="' + str(d) + '"]')
            click("#m-ok")
            click("#reply-refresh")
            expect(loc("#comment-" + str(c))).to_have_count(0)
            print(
                "PASS literal visitor text, pending counts, unsaved reply and navigation protections"
            )
            page.evaluate("scrollTo(0,0)")
            page.wait_for_timeout(200)
            page.evaluate(
                "document.querySelector('#desk-next').click();document.querySelector('#desk-next').click()"
            )
            expect(loc("#desk")).to_have_attribute("data-book", "2")
            click("#desk-next")
            expect(loc("#desk")).to_have_attribute("data-book", "0")
            page.emulate_media(reduced_motion="reduce")
            expect(loc("#btn-fx")).to_be_disabled()
            click("[data-mirror]")
            expect(loc(".desk-rift div")).to_have_count(0)
            click("#ab-btn-theme")
            expect(loc("#desk")).to_have_attribute("data-act", "0")
            click("#ab-btn-theme")
            page.emulate_media(reduced_motion="no-preference")
            expect(loc("#btn-fx")).to_be_enabled()
            click("#btn-fx")
            expect(loc("#btn-fx")).to_have_attribute("aria-pressed", "true")
            page.evaluate(
                """() => {window.observedStages=[]; const d=document.querySelector('#desk'); new MutationObserver(()=>window.observedStages.push([+d.dataset.book,+d.dataset.act,d.classList.contains('tearing')])).observe(d,{attributes:true,attributeFilter:['class','data-act','data-book']})}"""
            )
            click("[data-mirror]")
            expect(loc("#desk")).to_have_attribute("data-act", "3")
            expect(loc(".desk-gaze")).to_be_visible(timeout=6500)
            shot("red-eye")
            click("#ab-btn-theme")
            expect(loc("#desk")).to_have_attribute("data-act", "0")
            expect(loc(".desk-gaze")).to_be_hidden()
            click("#ab-btn-theme")
            page.wait_for_function(
                "document.querySelector('#desk').dataset.book==='1'", timeout=41000
            )
            steps = page.evaluate("window.observedStages")
            assert {0, 1, 2, 3, 4, 5, 6}.issubset({x[1] for x in steps}) and any(
                x[2] for x in steps
            )
            print(
                "PASS rapid navigation, reduced motion, random cuts, red eye, theme reset and full automatic loop"
            )
            assert not errors, errors
        finally:
            configure(mode="off", daily=30)
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--screens", type=Path)
    run(parser.parse_args().screens)
