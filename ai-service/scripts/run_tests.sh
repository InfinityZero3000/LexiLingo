#!/usr/bin/env bash
# The whole test suite, in five processes at once. One process for everything is killed for memory.
# Every test file is included by default; the few exceptions are listed in tests/conftest.py.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

PYTHON="${PYTHON:-python}"
LOGS="$(mktemp -d)"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-1}"

# No model downloads, no paid API, and no Ollama that happens to run on this machine.
export PYTHONPATH=. APP_ENV=testing ENVIRONMENT=development DEBUG=False LEARNER_STATE_MODE=off
export SECRET_KEY="${SECRET_KEY:-test-secret-key-not-for-production}"
export DATABASE_URL="${DATABASE_URL:-sqlite+aiosqlite:///./ci-ai.db}"
export OLLAMA_BASE_URL=http://127.0.0.1:1
for provider in GEMINI GROQ OPENAI; do export "${provider}_API_KEY=" "${provider}_API_KEYS="; done
export HF_HUB_OFFLINE=1 V3_FORCE_HASH_EMBEDDINGS=1 BENCHMARK_REDIS_DISABLED=1 TRACECAG_PREFER_CLOUD_LLM=false

# Slices are "a directory minus the other half", never a list of files: pytest skips the
# exceptions in tests/conftest.py only for paths it finds itself.
rest=() first=() second=() cag_first=() cag_second=() n=0
for file in tests/test_*.py; do
  if (( n++ % 2 )); then first+=("--ignore=${file}"); else second+=("--ignore=${file}"); fi
done
for file in tests/trace_cag/test_*.py; do
  if (( n++ % 2 )); then cag_first+=("--ignore=${file}"); else cag_second+=("--ignore=${file}"); fi
done
for dir in tests/*/; do
  dir="${dir%/}"
  first+=("--ignore=${dir}") second+=("--ignore=${dir}")
  case "${dir}" in tests/trace_cag | tests/__pycache__) ;; *) rest+=("${dir}") ;; esac
done

names=() pids=()
slice() {
  local name="$1"; shift
  "${PYTHON}" -m pytest "$@" --tb=short -q --durations=5 >"${LOGS}/${name}.log" 2>&1 &
  names+=("${name}") pids+=("$!")
}
slice top-1 tests "${first[@]}"
slice top-2 tests "${second[@]}"
slice trace_cag-1 tests/trace_cag "${cag_first[@]}"
slice trace_cag-2 tests/trace_cag "${cag_second[@]}"
slice packages "${rest[@]}"

failed=0
for i in "${!pids[@]}"; do
  if wait "${pids[$i]}"; then
    echo "ok   ${names[$i]}: $(tail -n 1 "${LOGS}/${names[$i]}.log")"
    grep -E "^[0-9.]+s (call|setup)" "${LOGS}/${names[$i]}.log" || true
  else
    failed=1
    echo "FAIL ${names[$i]}"
    cat "${LOGS}/${names[$i]}.log"
  fi
done
exit "${failed}"
