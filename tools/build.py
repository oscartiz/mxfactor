"""Create an application-only archive with no reports, user files or downloaded data."""

import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
MODULES = (
    "__init__.py",
    "__main__.py",
    "data.py",
    "engine.py",
    "market.py",
    "model.py",
    "research.py",
    "report.html",
)


def main():
    target = ROOT / "dist" / "mxfactor.pyz"
    target.parent.mkdir(exist_ok=True)
    items = {"__main__.py": b"from mxfactor.__main__ import main\nmain()\n"}
    for name in MODULES:
        source = ROOT / "mxfactor" / name
        if source.is_symlink():
            raise ValueError(f"unexpected symbolic link: {name}")
        items["mxfactor/" + name] = source.read_bytes()
    with ZipFile(target, "w") as out:
        for name, payload in sorted(items.items()):
            info = ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            out.writestr(info, payload, compress_type=ZIP_DEFLATED, compresslevel=9)
    subprocess.run([sys.executable, "-I", target, "--version"], check=True)
    checksum = f"{sha256(target.read_bytes()).hexdigest()}  {target.name}\n"
    target.with_suffix(".pyz.sha256").write_text(checksum, encoding="ascii")
    print(checksum, end="")


if __name__ == "__main__":
    main()
