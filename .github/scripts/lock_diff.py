"""PR body for a lock refresh: what moved, and what is new to the dependency tree."""
import re
import sys
from pathlib import Path

before_dir = Path(sys.argv[1])
PIN = re.compile(r"^([A-Za-z0-9._-]+)==(\S+)", re.M)

print("Monthly refresh from `scripts/lock-deps.sh --upgrade`: newest minor/patch releases published at least 7 days ago.")
print("torch and llama-cpp-python are held; a major version moves only by editing requirements.txt.\n")
for service in ("backend-service", "ai-service"):
    old = dict(PIN.findall((before_dir / f"{service}.before").read_text()))
    new = dict(PIN.findall(Path(service, "requirements.lock").read_text()))
    moved = [f"| {n} | {old[n]} | {v} |" for n, v in sorted(new.items()) if n in old and old[n] != v]
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    if not (moved or added or removed):
        continue
    print(f"### {service}\n")
    if moved:
        print("| Package | From | To |\n|---|---|---|")
        print("\n".join(moved) + "\n")
    if added:
        print("**New packages, check who publishes them before merging:** " + ", ".join(f"`{n}=={new[n]}`" for n in added) + "\n")
    if removed:
        print("Removed: " + ", ".join(f"`{n}`" for n in removed) + "\n")
print("## Deploy impact\n- [x] `backend-service` / `ai-service` images rebuild with these versions when merged.\n")
print("Opened by `.github/workflows/python-lock-refresh.yml`. **Press \"Approve and run\" on this PR** to start the checks; GitHub holds them for PRs the bot opens.")
