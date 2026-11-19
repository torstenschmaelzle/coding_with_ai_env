"""Download the pinned PlantUML jar into .tools/ (git-ignored) and verify its checksum.

Usage: python scripts/fetch_plantuml.py
The environment renders diagrams with this jar and PlantUML's built-in Smetana layout, so neither
Graphviz nor a PlantUML server is needed (Spike C, 2026-11-12). Requires Java ≥ 11 on PATH.
"""

import hashlib
import sys
import urllib.request
from pathlib import Path

VERSION = "1.2026.9"
URL = f"https://repo1.maven.org/maven2/net/sourceforge/plantuml/plantuml/{VERSION}/plantuml-{VERSION}.jar"
SHA256 = "96ace11f947a04a4320a413a0a2c6bad8b87daaac1869fe51e82622d812fe13c"
TARGET = Path(__file__).resolve().parent.parent / ".tools" / f"plantuml-{VERSION}.jar"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    if TARGET.exists() and sha256(TARGET) == SHA256:
        print(f"✓ {TARGET.name} already present")
        return 0
    TARGET.parent.mkdir(exist_ok=True)
    tmp = TARGET.with_suffix(".part")
    print(f"downloading PlantUML {VERSION} (~30 MB) from Maven Central …")
    urllib.request.urlretrieve(URL, tmp)
    digest = sha256(tmp)
    if digest != SHA256:
        tmp.unlink()
        print(f"✗ checksum mismatch: got {digest}")
        return 1
    tmp.rename(TARGET)
    print(f"✓ {TARGET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
