#!/usr/bin/env bash
# Unpack the wheel and sdist in DIR and scan what users will receive: gitleaks always, and the private denylist
# when DAMEDASHI_DENYLIST is set. Run it on a fresh build (release_build.sh does) and again on the files downloaded
# from the draft release, which are the signed bytes.
# Usage: scripts/scan_release.sh DIR
set -euo pipefail
dir=${1:?usage: scan_release.sh DIR}
py=${PYTHON:-python}
shopt -s nullglob
wheels=("$dir"/*.whl); sdists=("$dir"/*.tar.gz); boms=("$dir"/*.cdx.json)
if [ ${#wheels[@]} -ne 1 ] || [ ${#sdists[@]} -ne 1 ] || [ ${#boms[@]} -ne 1 ]; then
  echo "expected one wheel, one sdist and one SBOM in $dir"; exit 1
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/wheel" "$work/sdist"
"$py" -m zipfile -e "${wheels[0]}" "$work/wheel"
tar -xzf "${sdists[0]}" -C "$work/sdist"
cp "${boms[0]}" "$work/"
gitleaks dir --redact --no-banner "$work"
if [ "${DAMEDASHI_DENYLIST+x}" = x ]; then
  if [ ! -f "$DAMEDASHI_DENYLIST" ] || [ ! -r "$DAMEDASHI_DENYLIST" ] || [ ! -s "$DAMEDASHI_DENYLIST" ]; then
    echo "DAMEDASHI_DENYLIST is set but is not a readable, non-empty file"; exit 1
  fi
  rc=0
  grep -rqiF -f "$DAMEDASHI_DENYLIST" "$work" || rc=$?
  if [ "$rc" -eq 0 ]; then echo "a denylisted word is in the release files"; exit 1; fi
  if [ "$rc" -ge 2 ]; then echo "the denylist check could not run"; exit 1; fi
  echo "denylist: none found"
fi
