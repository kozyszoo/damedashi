"""Build exactly one wheel and one sdist without network access to unpinned tools, and fail unless each holds exactly the
expected files: no data, settings, images, links or history. Run after installing .github/requirements/tools.txt.
With --keep DIR the checked files are copied into DIR, so a release ships the very bytes that were checked."""
import argparse
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

MODULES = ["__init__", "__main__", "auth", "capture", "cli", "config", "i18n", "learn", "netpolicy", "review", "server", "store"]
WEB = ["app.html", "app.css", "app.js", "list.css"]
TESTS = ["test_capture", "test_documents", "test_flow", "test_netpolicy", "test_review", "test_store"]
WHEEL = {f"damedashi/{m}.py" for m in MODULES} | {f"damedashi/web/{w}" for w in WEB}
WHEEL_META = {"METADATA", "WHEEL", "RECORD", "entry_points.txt", "top_level.txt", "licenses/LICENSE"}
SDIST = ({"PKG-INFO", "setup.cfg", "pyproject.toml", "README.md", "LICENSE"} | {f"src/{p}" for p in WHEEL}
         | {f"tests/{t}.py" for t in TESTS}
         | {f"src/damedashi.egg-info/{n}" for n in ("PKG-INFO", "SOURCES.txt", "dependency_links.txt", "entry_points.txt",
                                                     "requires.txt", "top_level.txt")})


def check(found, want, label):
    found = set(found)
    return [f"{label}: unexpected {n}" for n in sorted(found - want)] + [f"{label}: missing {n}" for n in sorted(want - found)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", type=Path, help="empty or missing folder to copy the checked wheel and sdist into")
    args = ap.parse_args()
    if args.keep and args.keep.exists() and any(args.keep.iterdir()):
        print(f"{args.keep} is not empty")
        return 1
    root = Path(__file__).resolve().parent.parent
    problems = []
    with tempfile.TemporaryDirectory() as d:
        subprocess.run([sys.executable, "-m", "build", "--no-isolation", "--outdir", d, str(root)], check=True, capture_output=True)
        wheels, sdists = list(Path(d).glob("*.whl")), list(Path(d).glob("*.tar.gz"))
        if len(wheels) != 1 or len(sdists) != 1:
            print(f"expected one wheel and one sdist, got {len(wheels)} and {len(sdists)}")
            return 1
        names = [n for n in zipfile.ZipFile(wheels[0]).namelist() if not n.endswith("/")]
        info = [n for n in names if n.split("/")[0].endswith(".dist-info")]
        problems += check([n for n in names if n not in info], WHEEL, "wheel")
        problems += check(["/".join(n.split("/")[1:]) for n in info], WHEEL_META, "wheel metadata")
        with tarfile.open(sdists[0]) as t:
            members = t.getmembers()
            problems += [f"sdist: not a regular file {m.name}" for m in members if not (m.isfile() or m.isdir())]
            problems += check(["/".join(m.name.split("/")[1:]) for m in members if m.isfile()], SDIST, "sdist")
        if problems:
            print("\n".join(problems))
            return 1
        if args.keep:
            args.keep.mkdir(parents=True, exist_ok=True)
            for f in (wheels[0], sdists[0]):
                shutil.copy2(f, args.keep / f.name)
    print("distribution ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
