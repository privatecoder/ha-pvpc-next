"""Compare bundled runtime modules with the adjacent library checkouts."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "pvpc_next"
SOURCES = {
    "aiopvpc": ROOT.parent / "aiopvpc" / "aiopvpc",
    "pvpc_holidays": ROOT.parent / "spanish-pvpc-holidays" / "src" / "pvpc_holidays",
}


def main() -> int:
    """Report differences without changing the source or bundled files."""
    failures = 0
    for package, source in SOURCES.items():
        target = COMPONENT / package
        expected = {p.name for p in source.glob("*.py")} - {"cli.py"}
        present = {p.name for p in target.glob("*.py")}
        if not expected:
            print(f"{package}: missing source checkout")
            failures += 1
            continue
        for name in sorted(expected | present):
            if name in expected & present:
                data = (source / name).read_bytes()
                if package == "aiopvpc":
                    data = data.replace(b"from aiopvpc.", b"from .")
                    data = data.replace(b"from pvpc_holidays", b"from ..pvpc_holidays")
                if data == (target / name).read_bytes():
                    continue
            print(f"{package}/{name}: missing, extra or changed")
            failures += 1
    if not failures:
        print("Bundled runtime modules match both library checkouts.")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
