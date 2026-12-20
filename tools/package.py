"""Validate the Skill and build an installable ZIP using only Python 3.10+."""
import argparse
import hashlib
from pathlib import Path
import re
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "arch-scene"
FILES = (
    "SKILL.md",
    "agents/openai.yaml",
    "references/brief.md",
    "references/haiyantang.md",
    "references/project.md",
    "references/render.md",
    "references/research.md",
    "references/review.md",
    "references/sources.md",
    "references/tools.md",
    "scripts/blender_tasks.py",
    "scripts/scene.py",
)


def collect():
    payload = {}
    for name in FILES:
        file = SKILL / name
        if not file.is_file() or file.resolve() != file:
            raise ValueError(f"Missing file or symbolic link: {name}")
        content = file.read_text(encoding="utf-8")
        if not content.strip():
            raise ValueError(f"Empty file: {name}")
        if file.suffix == ".py":
            compile(content, name, "exec")
        if file.suffix == ".md":
            for href in re.findall(r"\]\(([^)]+)\)", content):
                if href.startswith(("https://", "http://", "#")):
                    continue
                target = (file.parent / href.split("#")[0]).resolve()
                if target.relative_to(SKILL).as_posix() not in FILES:
                    raise ValueError(f"Reference outside package: {href}")
        if name == "SKILL.md" and not content.startswith("---\nname: arch-scene\ndescription: "):
            raise ValueError("Invalid SKILL.md header")
        payload[f"arch-scene/{name}"] = content.encode("utf-8")
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check files without creating a ZIP")
    parser.add_argument("--out", type=Path, default=ROOT / "dist" / "arch-scene.zip")
    args = parser.parse_args()
    payload = collect()
    print(f"Validated {len(payload)} files")
    if args.check:
        return
    target = args.out
    target.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(target, "x") as archive:
        for name, data in payload.items():
            item = ZipInfo(name)
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            archive.writestr(item, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(target) as archive:
        if archive.testzip() or {key: archive.read(key) for key in archive.namelist()} != payload:
            raise ValueError("ZIP validation failed")
    print(f"{hashlib.sha256(target.read_bytes()).hexdigest()}  {target}")


if __name__ == "__main__":
    main()
