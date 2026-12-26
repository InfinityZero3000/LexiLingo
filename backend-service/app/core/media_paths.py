"""Where uploaded media lives inside the container (bind-mounted from the host checkout)."""

from pathlib import Path

MEDIA_DIR = Path("/app/data/media")
