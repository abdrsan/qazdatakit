"""Check built archives without extracting files or making network requests."""

import posixpath
import re
import tarfile
import tomllib
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit


def check_paths(names: set[str]) -> None:
    for name in names:
        path = PurePosixPath(name.casefold())
        if (
            path.is_absolute()
            or "\\" in name
            or ":" in name
            or {"reports", "audit", "fixtures"} & set(path.parts)
            or set(path.parts)
            & {"..", ".uv-cache", ".venv", "local", ".research", ".git"}
            or path.name.startswith(".env")
            or path.suffix in {".sqlite", ".sqlite3", ".parquet", ".pem"}
        ):
            raise ValueError(f"Unexpected archive path {name}")


def check_links(name: str, markdown: str, names: set[str]) -> int:
    count = 0
    for link in re.findall(r"\]\(([^)]+)\)", markdown):
        url = urlsplit(link)
        if url.scheme or url.netloc or not url.path:
            continue
        target = posixpath.normpath(
            posixpath.join(posixpath.dirname(name), unquote(url.path))
        )
        if target not in names:
            raise ValueError(f"{name} links to missing file {link}")
        count += 1
    return count


def check_wheel_sources(wheel: zipfile.ZipFile, src: Path) -> None:
    expected = {
        path.relative_to(src).as_posix()
        for path in (src / "qazdatakit").rglob("*")
        if path.is_file() and path.suffix in {".py", ".json"}
    }
    actual = {name for name in wheel.namelist() if name.startswith("qazdatakit/")}
    if actual != expected:
        raise ValueError(f"Wheel source list changed: {sorted(expected ^ actual)}")
    for name in sorted(expected):
        if wheel.read(name) != (src / name).read_bytes():
            raise ValueError(f"Stale wheel file {name}")


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]
    base = f"{project['name']}-{project['version']}"
    with zipfile.ZipFile(root / "dist" / f"{base}-py3-none-any.whl") as wheel:
        check_paths(set(wheel.namelist()))
        if wheel.testzip() is not None:
            raise ValueError("Wheel CRC check failed")
        check_wheel_sources(wheel, root / "src")
        metadata = wheel.read(f"{base}.dist-info/METADATA")
        if (root / "README.md").read_bytes().strip() not in metadata:
            raise ValueError("Wheel README is stale")
    with tarfile.open(root / "dist" / f"{base}.tar.gz") as archive:
        if any(not (item.isfile() or item.isdir()) for item in archive):
            raise ValueError("Unexpected non-regular sdist member")
        names = {item.name for item in archive if item.isfile()}
        check_paths(names)
        count = 0
        for name in sorted(names):
            member = archive.extractfile(name)
            if member is None:
                raise ValueError(name)
            data = member.read()
            source = root / PurePosixPath(name).relative_to(base)
            if source.name != "PKG-INFO" and data != source.read_bytes():
                raise ValueError(f"Stale sdist file {name}")
            if name.endswith(".md"):
                count += check_links(name, data.decode("utf-8"), names)
    print(f"{base} checked, {count} local Markdown links resolved")


if __name__ == "__main__":
    main()
