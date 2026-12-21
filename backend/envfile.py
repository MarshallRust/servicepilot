"""
Reads backend/.env if there is one and puts its settings in the environment. Anything
already set in the real environment wins.

It's for the Mac, so SP_DATABASE_URL doesn't have to be typed every time the server starts.
On the Linux box the settings come from /etc/servicepilot.env through systemd instead.
.env is gitignored because it has the database password in it.
"""
import os
from pathlib import Path


def load(path=Path(__file__).parent / ".env"):
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
