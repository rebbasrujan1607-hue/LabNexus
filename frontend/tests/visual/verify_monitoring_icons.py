"""Local-only visual check using system artwork and synthetic telemetry. No server credentials."""

from hashlib import sha256
import json
from pathlib import Path
import sys

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "lab-agent"))
from application_icons import _mac_extract


def main():
    paths = {
        "Finder": "/System/Library/CoreServices/Finder.app",
        "Notes": "/System/Applications/Notes.app",
        "Calculator": "/System/Applications/Calculator.app",
        "Terminal": "/System/Applications/Utilities/Terminal.app",
    }
    extracted = _mac_extract(list(paths.values()))
    if len(extracted) != len(paths):
        raise RuntimeError("Required macOS system icon resources are unavailable.")
    images = {sha256(raw).hexdigest(): raw for raw in extracted.values()}
    hashes = {name: sha256(extracted[path]).hexdigest() for name, path in paths.items()}
    output = ROOT / "docs/screenshots/monitoring-dynamic"
    output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for label, width, height, theme in [
            ("dark", 1536, 1024, "dark"), ("light", 1536, 1024, "light"),
            ("macbook", 1440, 900, "dark"), ("mobile", 390, 844, "light"),
        ]:
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
            page.add_init_script("window.__monitoringIconFixture = " + json.dumps(hashes))
            def serve(route):
                digest = route.request.url.rsplit("/", 1)[-1]
                route.fulfill(status=200 if digest in images else 404, content_type="image/png",
                              body=images.get(digest, b""))
            page.route("**/api/monitoring/icons/**", serve)
            page.goto("http://127.0.0.1:5174/tests/visual/monitoring.html?theme=" + theme)
            page.get_by_role("heading", name="Installed Software").wait_for()
            page.locator('img[src^="/api/monitoring/icons/"]').first.wait_for()
            page.wait_for_function("Array.from(document.querySelectorAll('img[src^=\"/api/monitoring/icons/\"]')).every(i => i.complete && i.naturalWidth === 64)")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(path=str(output / (label + ".png")), full_page=label == "mobile")
            if label == "dark":
                page.get_by_role("button", name="Search all software").click()
                dialog = page.get_by_role("dialog")
                dialog.get_by_role("searchbox").fill("Calculator")
                assert dialog.get_by_role("status").inner_text().startswith("1 of")
                page.screenshot(path=str(output / "software-expanded.png"))
                page.keyboard.press("Escape")
                page.get_by_role("button", name="Open windows").click()
                page.get_by_role("button", name="View searchable list").first.click()
                page.get_by_role("dialog").wait_for()
                page.screenshot(path=str(output / "activity-expanded.png"))
                # A rejected or corrupt native image must fall back without breaking the list.
                page.keyboard.press("Escape")
                page.route("**/api/monitoring/icons/1/" + hashes["Notes"],
                           lambda route: route.fulfill(status=404, body=""))
                page.reload()
                notes = page.locator(".monitoring-software-tags .monitoring-tag").filter(has_text="Notes")
                notes.locator(".monitoring-app-icon--fallback").wait_for()
            print(label, width, height, "native images", page.locator('img[src^="/api/monitoring/icons/"]').count())
            page.close()
        browser.close()


if __name__ == "__main__":
    main()
