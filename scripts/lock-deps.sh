#!/usr/bin/env bash
# Regenerate the Python lockfiles that CI and both Dockerfiles install.
#   scripts/lock-deps.sh             add or drop packages after a requirements.txt edit, keep other pins
#   scripts/lock-deps.sh --upgrade   newest minor/patch releases that are at least a week old
#   scripts/lock-deps.sh --check     fail when a lockfile no longer matches its requirements.txt
# A major version or a held package moves only by editing requirements.txt.
set -euo pipefail
cd "$(dirname "$0")/.."

mode="${1:-}"
case "$mode" in "" | --upgrade | --check) ;; *) sed -n '2,6p' "$0"; exit 2 ;; esac

# Large builds that are moved on purpose (torch is also pinned in constraints-ai.txt).
HELD_PACKAGES="torch llama-cpp-python"
COOLDOWN_DAYS=7

# One constraint per locked package: stay below the next major (the next minor for 0.x)
# and keep held packages exactly where they are.
upgrade_caps() {
  python3 - "$1" "$HELD_PACKAGES" <<'PY'
import re, sys
held = set(sys.argv[2].split())
for line in open(sys.argv[1]):
    match = re.match(r"^([A-Za-z0-9._-]+)==([0-9]+)(?:\.([0-9]+))?([^\s;#]*)", line)
    if not match:
        continue
    name, major, minor, rest = match[1], int(match[2]), int(match[3] or 0), match[4]
    if name.lower() in held:
        print(f"{name}=={major}.{minor}{rest}")
    elif major == 0:
        print(f"{name}<0.{minor + 1}")
    else:
        print(f"{name}<{major + 1}")
PY
}

# Packages the cooldown pass moved backwards, written back at their locked version.
# They are exempt from the cooldown, which is how they got into the lock in the first place.
kept_back() {
  python3 - "$1" "$2" <<'PY'
import re, sys
from packaging.version import Version
pins = lambda path: dict(re.findall(r"^([A-Za-z0-9._-]+)==(\S+)", open(path).read(), re.M))
old, new = pins(sys.argv[1]), pins(sys.argv[2])
for name, version in old.items():
    if name in new and Version(new[name]) < Version(version):
        print(f"{name}=={version}")
PY
}

compile() {
  local service="$1" python="$2" target="$3"; shift 3
  uv pip compile "$service/requirements.txt" "$@" --quiet --no-annotate \
    --python-version "$python" --python-platform x86_64-manylinux_2_34 \
    --custom-compile-command "scripts/lock-deps.sh" -o "$target" > /dev/null
}

lock() {
  local service="$1" python="$2"; shift 2
  local out="$service/requirements.lock"
  case "$mode" in
    "") compile "$service" "$python" "$out" "$@" ;;
    --check)
      local fresh
      fresh="$(mktemp)"
      cp "$out" "$fresh"
      compile "$service" "$python" "$fresh" "$@"
      diff -u "$out" "$fresh" || { echo "$out is out of date: run scripts/lock-deps.sh" >&2; exit 1; }
      rm -f "$fresh"
      ;;
    --upgrade)
      local caps candidate keep cutoff now
      caps="$(mktemp)"; candidate="$(mktemp)"; keep="$(mktemp)"
      upgrade_caps "$out" > "$caps"
      now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
      cutoff="$(python3 -c "import datetime as d; print((d.datetime.now(d.timezone.utc) - d.timedelta(days=$COOLDOWN_DAYS)).strftime('%Y-%m-%dT%H:%M:%SZ'))")"
      compile "$service" "$python" "$candidate" "$@" --upgrade -c "$caps" --exclude-newer "$cutoff"
      kept_back "$out" "$candidate" > "$keep"
      local exempt=()
      while read -r pin; do exempt+=(--exclude-newer-package "${pin%%==*}=$now"); done < "$keep"
      compile "$service" "$python" "$out" "$@" --upgrade -c "$caps" -c "$keep" --exclude-newer "$cutoff" ${exempt[@]+"${exempt[@]}"}
      rm -f "$caps" "$candidate" "$keep"
      ;;
  esac
}

# Python versions match the FROM lines of each Dockerfile.prod.
lock backend-service 3.13
lock ai-service 3.11 -c ai-service/constraints-ai.txt \
  --extra-index-url https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match
