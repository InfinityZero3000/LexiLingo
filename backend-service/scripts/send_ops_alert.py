"""Mail one operations alert right now: `... | python scripts/send_ops_alert.py "subject"`.

Used by scripts/capacity-watch.sh when a container is down. The normal error mail is sent by a
beat task, so it cannot report that beat or the worker is the thing that died.
"""

import asyncio
import html
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.config import settings
from app.services.ops_errors import send_report


def main() -> int:
    subject = " ".join(sys.argv[1:]).strip() or "LexiLingo operations alert"
    text = sys.stdin.read(20_000).strip()
    recipients = [r.strip() for r in settings.OPS_ERROR_REPORT_RECIPIENTS.split(",") if r.strip()]
    sent = asyncio.run(send_report(recipients, subject, text, f"<pre>{html.escape(text)}</pre>"))
    return 0 if sent else 1


if __name__ == "__main__":
    sys.exit(main())
