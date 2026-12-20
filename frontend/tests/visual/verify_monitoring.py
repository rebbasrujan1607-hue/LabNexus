"""Optional browser check. Requires Playwright and Chromium; no application services needed."""
from pathlib import Path
import argparse

from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:5174")
    parser.add_argument("--output", default="docs/screenshots/monitoring-premium")
    args = parser.parse_args()
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    cases = [
        ("reference-dark", 1536, 1024, 1, "dark"),
        ("reference-light", 1536, 1024, 1, "light"),
        ("macbook-dark", 1440, 900, 2, "dark"),
        ("mobile-light", 390, 844, 3, "light"),
    ]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for name, width, height, dpr, theme in cases:
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=dpr)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(args.base_url + "/tests/visual/monitoring.html?theme=" + theme)
            page.get_by_role("heading", name="Installed Software").wait_for()
            page.evaluate("document.fonts.ready")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), name
            assert page.locator(".monitoring-metric").count() == 4
            assert page.locator(".monitoring-activity__groups .monitoring-activity-group").count() == 3
            assert not errors, errors
            print(name, page.evaluate("({width: innerWidth, height: innerHeight, dpr: devicePixelRatio})"))
            page.screenshot(path=str(output / (name + ".png")), full_page=name == "mobile-light")
            if name == "reference-dark":
                page.locator(".monitoring-inventory__category").first.get_by_role("button", name="+ 2 more").click()
                dialog = page.get_by_role("dialog")
                dialog.wait_for()
                dialog.get_by_role("searchbox").fill("Chrome")
                assert dialog.get_by_role("status").inner_text() == "1 of 12 entries"
                page.screenshot(path=str(output / "software-expanded.png"))
                page.keyboard.press("Escape")
                dialog.wait_for(state="hidden")
                page.get_by_role("button", name="Open windows").click()
                page.get_by_role("button", name="View searchable list").first.click()
                dialog.wait_for()
                page.screenshot(path=str(output / "activity-expanded.png"))
                page.keyboard.press("Escape")
                page.get_by_role("button", name="+ 6 more").click()
                assert page.locator(".monitoring-diagnostic-card").count() == 12
            page.close()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(args.base_url + "/tests/visual/monitoring.html?state=attention")
        page.get_by_text("Needs attention", exact=True).wait_for()
        page.get_by_text("Failed", exact=True).wait_for()
        page.get_by_role("button", name="+ 6 more").click()
        page.get_by_text("Unsupported", exact=True).wait_for()
        page.goto(args.base_url + "/tests/visual/monitoring.html?state=offline")
        page.get_by_text("Current system condition is unavailable.", exact=True).wait_for()
        assert page.get_by_text("System healthy", exact=True).count() == 0
        page.close()
        browser.close()


if __name__ == "__main__":
    main()
