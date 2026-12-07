"""Hilfsskript fuer den Release-Workflow.

version: gibt die Version aus manifest.json aus und bricht ab, wenn sie nicht zu const.py passt.
notes <version>: gibt den Eintrag dieser Version aus dem Abschnitt "Aenderungen" der README aus.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPONENT = ROOT / "custom_components" / "extended_shuttercontrol"


def version() -> str:
    manifest = json.loads((COMPONENT / "manifest.json").read_text(encoding="utf-8"))["version"]
    match = re.search(r'^VERSION = "([^"]+)"', (COMPONENT / "const.py").read_text(encoding="utf-8"), re.M)
    const = match.group(1) if match else None
    if not re.fullmatch(r"\d+\.\d+\.\d+", manifest):
        sys.exit(f"Ungueltige Version in manifest.json: {manifest}")
    if manifest != const:
        sys.exit(f"Version in manifest.json ({manifest}) passt nicht zu const.py ({const})")
    return manifest


def notes(ver: str) -> str:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    parts = readme.split("## Änderungen", 1)
    if len(parts) == 2:
        section = parts[1].split("\n## ", 1)[0]
        match = re.search(
            rf"\*\*{re.escape(ver)}\*\*(.*?)(?=\n\*\*\d+\.\d+\.\d+\*\*|\Z)", section, re.S
        )
        if match and match.group(1).strip():
            return match.group(1).strip() + "\n"
    return f"Extended ShutterControl {ver}\n"


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "version":
        print(f"version={version()}")
    elif len(sys.argv) >= 3 and sys.argv[1] == "notes":
        print(notes(sys.argv[2]), end="")
    else:
        sys.exit("Aufruf: release_info.py version | notes <version>")
