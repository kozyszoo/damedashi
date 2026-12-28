#!/usr/bin/env bash
# Build the files of one release into OUT and check them, without signing anything.
# Usage: scripts/release_build.sh OUT [TAG]
# Needs: the packages from .github/requirements/tools.txt in the running python, and gitleaks on PATH.
# Steps: versions agree with TAG -> check_dist builds once and keeps the checked wheel and sdist -> SBOM of the
# installed wheel and its locked dependencies -> unpack both archives and scan them with gitleaks -> SHA256SUMS.
set -euo pipefail
out=${1:?usage: release_build.sh OUT [TAG]}
tag=${2:-}
py=${PYTHON:-python}
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"

version=$("$py" -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')
module=$("$py" -c 'import ast, pathlib
for n in ast.parse(pathlib.Path("src/damedashi/__init__.py").read_text()).body:
    if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "__version__":
        print(n.value.value)')
if [ "$version" != "$module" ]; then
  echo "pyproject.toml says $version but __version__ says $module"; exit 1
fi
if [ -n "$tag" ] && [ "$tag" != "v$version" ]; then
  echo "tag $tag does not match version $version"; exit 1
fi

"$py" scripts/check_dist.py --keep "$out"
wheel=$(ls "$out"/*.whl)
sdist=$(ls "$out"/*.tar.gz)

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# SBOM: a clean environment holding only the wheel and the hash-locked runtime dependencies (extras included).
"$py" -m venv --without-pip "$work/env"
"$py" -m pip --python "$work/env/bin/python" install -q --require-hashes -r .github/requirements/ci.txt
"$py" -m pip --python "$work/env/bin/python" install -q --no-deps "$wheel"
epoch=$(git log -1 --format=%ct)
case "$epoch" in ''|*[!0-9]*) echo "could not read the commit time"; exit 1;; esac
# every requirement of the wheel, extras included, must be met by what the lock installed
"$py" - "$work/env" <<'PY'
import sys, sysconfig
from importlib import metadata
from packaging.requirements import Requirement
site = sysconfig.get_paths(vars={"base": sys.argv[1], "platbase": sys.argv[1]})["purelib"]
have = {d.metadata["Name"].lower().replace("_", "-"): d.version for d in metadata.distributions(path=[site])}
me = next(d for d in metadata.distributions(path=[site]) if d.metadata["Name"] == "damedashi")
bad = []
for line in me.requires or []:
    r = Requirement(line)
    if r.marker and not any(r.marker.evaluate({"extra": e}) for e in ("", "web", "markdown")):
        continue
    v = have.get(r.name.lower().replace("_", "-"))
    if v is None or not r.specifier.contains(v, prereleases=True):
        bad.append(f"{r} (installed: {v})")
if bad:
    sys.exit("the lock does not meet the wheel's requirements: " + "; ".join(bad))
PY
SOURCE_DATE_EPOCH="$epoch" "$py" -m cyclonedx_py environment \
  --pyproject pyproject.toml --mc-type application --output-reproducible \
  -o "$out/damedashi-$version.cdx.json" "$work/env/bin/python"
"$py" - "$out/damedashi-$version.cdx.json" "$version" "$work/env" <<'PY'
import json, sys, sysconfig
from importlib import metadata
bom = json.load(open(sys.argv[1]))
names = {c["name"].lower(): c["version"] for c in bom.get("components", [])}
site = sysconfig.get_paths(vars={"base": sys.argv[3], "platbase": sys.argv[3]})["purelib"]
env = {d.metadata["Name"].lower(): d.version for d in metadata.distributions(path=[site])}
env.pop("damedashi", None)
main = bom["metadata"]["component"]
problems = []
if (main["name"], main["version"]) != ("damedashi", sys.argv[2]):
    problems.append(f"root component is {main['name']} {main['version']}")
if names != env:
    problems.append(f"components {sorted(names.items())} differ from the environment {sorted(env.items())}")
text = open(sys.argv[1]).read()
for leak in ("/Users/", "/home/", "/private/", "/tmp/", "file:"):
    if leak in text:
        problems.append(f"{leak!r} appears in the SBOM")
if problems:
    sys.exit("SBOM: " + "; ".join(problems))
print(f"SBOM ok: {len(names)} components")
PY

# Unpack both archives and scan what users will actually receive.
"$root/scripts/scan_release.sh" "$out"

(cd "$out" && shasum -a 256 -- *.whl *.tar.gz *.cdx.json > SHA256SUMS)
echo "release files in $out:"
ls -1 "$out"
