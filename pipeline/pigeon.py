from __future__ import annotations

import os
from pathlib import Path


# Pigeon daemon endpoint, used by ``pipeline.alerts`` to post to Telegram.
PIGEON_DAEMON_URL = os.environ.get("PIGEON_DAEMON_URL", "http://127.0.0.1:4731")


def daemon_auth_headers() -> dict[str, str]:
    """Bearer header for pigeon, when the daemon on this host runs with auth on.

    Devbox runs the daemon with auth disabled and so needs nothing here, but a
    missing header against an auth-enabled daemon is a 401 -- which silently
    drops the alert it was meant to carry.
    Resolution order matches the ``oc-pool-attach`` convention: env var first,
    then the sops secret file.
    """
    token = os.environ.get("PIGEON_DAEMON_AUTH_TOKEN", "").strip()
    if not token:
        token_file = os.environ.get(
            "PIGEON_DAEMON_AUTH_TOKEN_FILE", "/run/secrets/pigeon_daemon_auth_token"
        )
        try:
            token = Path(token_file).read_text().strip()
        except OSError:
            token = ""
    return {"Authorization": f"Bearer {token}"} if token else {}
