import hashlib
import sys
import sysconfig
from importlib.metadata import distribution
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "requirements.txt"


def requirements():
    return dict(line.split("==") for line in LOCK.read_text().splitlines() if line.strip())


def check():
    if sys.version_info[:2] != (3, 14):
        raise RuntimeError("Use the project's Python 3.14 qt-env")
    for name, version in requirements().items():
        if distribution(name).version != version:
            raise RuntimeError(f"Check qt-env pin for {name}")


def package():
    check()
    base = Path(sys.base_prefix)
    packages = Path(sysconfig.get_path("purelib"))
    output = ROOT / "build/dev" / (hashlib.sha256(LOCK.read_bytes()).hexdigest() + ".zip")
    output.parent.mkdir(exist_ok=True, parents=True)
    if output.exists():
        return output
    files = {}
    for folder in ("Lib", "DLLs", "tcl", ""):
        for path in (base / folder).glob("**/*" if folder else "*"):
            relative = path.relative_to(base)
            if path.is_file() and not {"site-packages", "__pycache__", "test", "idlelib"}.intersection(relative.parts):
                files[relative] = path
    for name in requirements():
        dist = distribution(name)
        for item in dist.files:
            path = Path(item.locate()).resolve()
            if path.is_relative_to(packages) and path.suffix != ".pyc" and item.hash:
                files[Path("Lib/site-packages") / path.relative_to(packages)] = path
    temporary = output.with_suffix(".tmp")
    with ZipFile(temporary, "w", ZIP_DEFLATED, compresslevel=1) as archive:
        for relative, path in files.items():
            archive.write(path, relative)
    temporary.replace(output)
    return output


if __name__ == "__main__":
    print(package())
