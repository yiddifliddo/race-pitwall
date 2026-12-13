"""The Claude link's packages that go into RaceEngineer.exe, pinned, for build.ps1.

    python packaging\\claude_packages.py check              the build Python has exactly these
                                                         versions, and anthropic can send the
                                                         app's request (not too old)
    python packaging\\claude_packages.py packed <toc file>  PyInstaller's analysis of the build
                                                         holds each one's code

Anthropic's package (anthropic) and everything it imports on Windows. Each one is credited in
THIRD-PARTY-NOTICES.txt at this exact version, with its licence in licences\\, copied from the
package's own dist-info. A different version would make those credits wrong, so the build stops
until the pins, the notices and the licences are brought up to date together.

aiohttp is not here: it is an optional extra of anthropic, not installed, and anthropic's
vendored aiohttp transport (anthropic._vendor) is left out of the build.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Distribution name: (version, a module of its code that must be packed).
PACKAGES = {
    "anthropic": ("2.20.0", "anthropic._client"),
    "annotated-types": ("0.8.0", "annotated_types"),
    "anyio": ("4.16.0", "anyio._backends._asyncio"),
    "docstring-parser": ("0.18.0", "docstring_parser"),
    "h11": ("0.16.0", "h11"),
    "httpcore2": ("2.18.1", "httpcore2._ssl"),
    "httpx2": ("2.18.1", "httpx2._client"),
    "idna": ("3.22", "idna"),
    "jiter": ("0.19.0", "jiter"),
    "opentelemetry-api": ("1.46.1", "opentelemetry.trace"),
    "pydantic": ("2.14.4", "pydantic.main"),
    "pydantic-core": ("2.50.5", "pydantic_core.core_schema"),
    "sniffio": ("1.3.1", "sniffio"),
    "truststore": ("0.10.5", "truststore._windows"),
    "typing-extensions": ("4.16.0", "typing_extensions"),
    "typing-inspection": ("0.4.5", "typing_inspection"),
}


def check() -> list[str]:
    """What is wrong with the build Python's copies (empty: all good)."""
    import importlib.metadata as md
    problems = []
    for name, (version, _module) in PACKAGES.items():
        try:
            found = md.version(name)
        except md.PackageNotFoundError:
            problems.append(f"{name} is not installed (needed: {version})")
            continue
        if found != version:
            problems.append(f"{name} is {found}, the notices credit {version}")
    if not problems:
        root = str(Path(__file__).resolve().parent.parent)
        sys.path.insert(0, root)
        import anthropic
        from race_engineer import claude_key
        from race_engineer.strategist import request_params
        if claude_key.package_too_old(anthropic, request_params("", "low")):
            problems.append(f"anthropic {anthropic.__version__} cannot send the app's request (too old)")
    return problems


def packed(toc: Path) -> list[str]:
    """The packages whose code is missing from PyInstaller's analysis (empty: all packed)."""
    text = toc.read_text(encoding="utf-8", errors="replace")
    return [name for name, (_v, module) in PACKAGES.items() if f"'{module}'" not in text]


def main(argv: list[str]) -> int:
    if argv[:1] == ["check"]:
        problems = check()
        for p in problems:
            print(f"  {p}")
        if not problems:
            print("Claude link packages: " + ", ".join(f"{n} {v}" for n, (v, _m) in PACKAGES.items()))
        return 1 if problems else 0
    if argv[:1] == ["packed"] and len(argv) == 2:
        missing = packed(Path(argv[1]))
        if missing:
            print("  not packed: " + ", ".join(missing))
        return 1 if missing else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
