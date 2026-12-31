"""Optional local-only desktop artwork counts. No client, enrollment or reports."""

import sys
from pathlib import Path


def main():
    if sys.platform != "win32":
        raise SystemExit("Windows only")
    if (
        input(
            "As device owner, allow a local check of installed app names, shortcuts and icons? Type CHECK: "
        )
        != "CHECK"
    ):
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from advanced import _desktop_apps, _name
    from application_icons import attach_icons

    entries, inventory_state = _desktop_apps("Windows")
    seen = set()
    items = []
    for name, _, target in entries[:280]:
        name = _name(name)
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            items.append(
                dict(
                    name=name,
                    category="desktop",
                    source="installed",
                    _windows_executable=target,
                )
            )
    counts = {}
    attach_icons(items, [], "Windows", limit=560, stats=counts)
    print("Inventory", inventory_state, "truncated", len(entries) > 280)
    print("With artwork", sum("icon_sha256" in x for x in items), "of", len(items))
    print("Local extraction only", counts)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit("Local artwork check stopped. " + type(exc).__name__) from None
