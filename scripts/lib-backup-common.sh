#!/usr/bin/env bash
# Shared helpers for backup / restore / verify. Source, do not execute.

# Absolute floor only catches an empty or header-only dump. Real sizes differ
# wildly per store (prod postgres ~1.8MB gzipped, mongo ~79KB), so a single
# constant is either useless or rejects a good backup — the 100KB value first
# tried here failed a perfectly valid mongo dump.
: "${MIN_BACKUP_BYTES:=8192}"
# The useful signal is a sudden collapse against the previous good backup of
# the same store, which adapts as the data grows.
: "${SHRINK_FAIL_RATIO:=50}"   # fail under this percent of the previous backup

log() { printf '[%s] %s\n' "${SCRIPT_NAME:-backup}" "$*"; }
die() { printf '[%s] ERROR: %s\n' "${SCRIPT_NAME:-backup}" "$*" >&2; exit 1; }

file_size() {
  # macOS and GNU stat disagree on flags; wc -c works on both.
  wc -c < "$1" | tr -d '[:space:]'
}

# Fail loudly rather than let a truncated or empty dump masquerade as a backup.
assert_gzip_intact() {
  local file="$1" label="$2" size
  [[ -f "${file}" ]] || die "${label}: file missing (${file})"
  size="$(file_size "${file}")"
  if (( size < MIN_BACKUP_BYTES )); then
    die "${label}: only ${size} bytes (< ${MIN_BACKUP_BYTES}) — dump almost certainly failed"
  fi
  gzip -t "${file}" 2>/dev/null || die "${label}: gzip integrity check failed — file is corrupt"
  log "${label}: OK (${size} bytes, gzip intact)"
}

# Catch a dump that succeeded technically but lost most of its content — a
# wrong --db, a half-empty database, a truncated stream.
assert_not_shrunk() {
  local file="$1" label="$2"
  local dir prefix prev prev_size size floor
  dir="$(cd "$(dirname "${file}")" && pwd)"
  prefix="$(basename "${file}" | sed -E 's/_[0-9]{8}T[0-9]{6}Z.*//')"

  # Newest same-store backup that is not the one we just wrote.
  prev="$(find "${dir}" -maxdepth 1 -name "${prefix}_*" ! -name "$(basename "${file}")" \
    | sort | tail -1)"
  if [[ -z "${prev}" ]]; then
    log "${label}: no previous backup to compare against (first run)"
    return 0
  fi

  size="$(file_size "${file}")"
  prev_size="$(file_size "${prev}")"
  (( prev_size > 0 )) || return 0
  floor=$(( prev_size * SHRINK_FAIL_RATIO / 100 ))

  if (( size < floor )); then
    die "${label}: ${size} bytes is under ${SHRINK_FAIL_RATIO}% of the previous backup (${prev_size} bytes, $(basename "${prev}")) — data appears to be missing"
  fi
  log "${label}: size sane vs previous ($(basename "${prev}"): ${prev_size} bytes)"
}

# Sets are named by UTC stamp (YYYYMMDDTHHMMSSZ), so string order is time order.
stamp_before() {
  local at=$(( ${NOW_EPOCH:-$(date +%s)} - $1 ))
  date -u -d "@${at}" +%Y%m%dT%H%M%SZ 2>/dev/null || date -u -r "${at}" +%Y%m%dT%H%M%SZ
}

# Which sets to delete. stdin: stamps; stdout: the stamps to remove.
# Everything from the last <hours> stays, then the first set of each 6-hour slot until <days>.
# The newest <floor> sets always stay, so an outage cannot age out the last good copies.
sets_to_prune() {
  local hours="$1" days="$2" floor="$3"
  sort -r | awk -v all="$(stamp_before $((hours * 3600)))" -v old="$(stamp_before $((days * 86400)))" -v floor="${floor}" '
    { stamp[NR] = $1; slot[NR] = substr($1, 1, 9) int(substr($1, 10, 2) / 6); first[slot[NR]] = $1 }
    END {
      for (i = floor + 1; i <= NR; i++) {
        if (stamp[i] >= all) continue
        if (stamp[i] < old || first[slot[i]] != stamp[i]) print stamp[i]
      }
    }'
}

prune_backup_sets() {
  local dir="$1" stamp
  shift
  find "${dir}" -maxdepth 1 -name 'manifest_*.txt' | sed -E 's/.*manifest_([0-9TZ]+)\.txt$/\1/' | sets_to_prune "$@" \
    | while read -r stamp; do
        rm -f "${dir}/postgres_${stamp}.sql.gz" "${dir}/mongodb_${stamp}.archive.gz" "${dir}/manifest_${stamp}.txt"
        echo "${stamp}"
      done
}

# Verify against the manifest written at backup time, when one exists.
verify_against_manifest() {
  local file="$1"
  local dir stamp manifest expected actual
  dir="$(cd "$(dirname "${file}")" && pwd)"
  stamp="$(basename "${file}" | sed -E 's/^[a-z]+_([0-9TZ]+)\..*/\1/')"
  manifest="${dir}/manifest_${stamp}.txt"

  if [[ ! -f "${manifest}" ]]; then
    log "WARNING: no manifest for $(basename "${file}") — checksum not verified"
    return 0
  fi

  expected="$(grep -F "$(basename "${file}")" "${manifest}" | awk '{print $1}' | head -1)"
  if [[ -z "${expected}" ]]; then
    log "WARNING: $(basename "${file}") absent from manifest — checksum not verified"
    return 0
  fi

  if command -v sha256sum >/dev/null 2>&1; then
    actual="$(sha256sum "${file}" | awk '{print $1}')"
  else
    actual="$(shasum -a 256 "${file}" | awk '{print $1}')"
  fi

  [[ "${expected}" == "${actual}" ]] \
    || die "$(basename "${file}"): checksum mismatch — backup is corrupt or was tampered with"
  log "$(basename "${file}"): checksum matches manifest"
}

# Status files the admin dashboard reads (backend mounts STATE_DIR read-only).
# One flat JSON object per file, written atomically; never fatal to the caller.
# Usage: write_status backup-last.json result=ok at="$(date -u +%FT%TZ)" bytes=123
STATE_DIR="${STATE_DIR:-/var/lib/lexilingo}"
write_status() {
  local name="$1"; shift
  local tmp="${STATE_DIR}/.${name}.$$" first=1 pair key val body=""
  mkdir -p "${STATE_DIR}" 2>/dev/null || return 0
  for pair in "$@"; do
    key="${pair%%=*}"; val="${pair#*=}"
    (( first )) || body+=","
    first=0
    if [[ "${val}" =~ ^[0-9]+$ || "${val}" == true || "${val}" == false ]]; then
      body+="\"${key}\":${val}"
    else
      val="${val//\\/}"; val="${val//\"/}"
      body+="\"${key}\":\"${val}\""
    fi
  done
  { printf '{%s}\n' "${body}" > "${tmp}" && chmod 0644 "${tmp}" && mv -f "${tmp}" "${STATE_DIR}/${name}"; } 2>/dev/null || rm -f "${tmp}" 2>/dev/null
  return 0
}
