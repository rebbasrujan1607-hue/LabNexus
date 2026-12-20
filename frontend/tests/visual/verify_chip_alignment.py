"""Check software chip alignment against the isolated visual fixture."""

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:5189")
    parser.add_argument("--output", default="docs/screenshots/monitoring-chip-alignment")
    args = parser.parse_args()
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    names = ["GCC", "C++", "httpx", "pip", "httpcore", "pillow", "h11", "Git", "VS Code"]

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for theme in ("dark", "light"):
            for width, height in ((1440, 900), (390, 844)):
                page = browser.new_page(viewport={"width": width, "height": height})
                page.goto(f"{args.base_url}/tests/visual/monitoring.html?theme={theme}")
                inventory = page.locator(".monitoring-inventory")
                inventory.wait_for()
                page.evaluate("document.fonts.ready")
                for name in names:
                    category = "Development tools" if name in ("GCC", "C++", "Git", "VS Code") else "Libraries & dependencies"
                    group = inventory.locator(".monitoring-inventory__category").filter(has_text=category)
                    chip = group.locator(f'.monitoring-tag[title^="{name}"]')
                    assert chip.count() == 1, name
                    result = chip.evaluate("""el => {
                      const icon = el.querySelector('.monitoring-tag__icon');
                      const label = el.querySelector('.monitoring-tag__label');
                      const i = icon.getBoundingClientRect(), l = label.getBoundingClientRect();
                      const child = icon.firstElementChild.getBoundingClientRect();
                      return {centerDelta: Math.abs((i.top + i.bottom - l.top - l.bottom) / 2),
                        gap: l.left - i.right, width: i.width, height: i.height,
                        contained: child.left >= i.left - 1 && child.right <= i.right + 1 &&
                          child.top >= i.top - 1 && child.bottom <= i.bottom + 1};
                    }""")
                    assert result["centerDelta"] <= 1 and result["gap"] >= 7, (name, result)
                    assert result["width"] == 20 and result["height"] == 20 and result["contained"], (name, result)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                inventory.screenshot(path=str(output / f"{theme}-{width}.png"))
                print(f"{theme} {width}x{height}: {len(names)} chips aligned")
                page.close()
        browser.close()


if __name__ == "__main__":
    main()
