# Test Project

Minimal Python test project scaffold.

Run locally:

```bash
./run_tests.sh
```

---

## Host Command Server (Command Uploader)

This repository includes a small HTTPS-enabled host command server and web UI used to upload, queue, and sequentially process textual command files for local automation and testing.

Key features:

- Upload & Queue: enqueue command files from the UI; processed one-at-a-time with a configurable delay.
- Admin endpoints: archive commands, rotate security logs, inspect a bundled reference archive, list and load existing commands.
- Security: simple token-based auth with optional TLS (supply your cert/key).
- Logging & rotation: CSV command log, security logs with rotation, and per-command `.processed` markers.
- UI: Bootstrap-based single-page UI with queue badge, modal for queued/recent items, and Load/Repush actions.

Primary files:

- `src/test_project/server.py` — main HTTP server, endpoints, TLS setup, security logging, queue integration.
- `src/test_project/queue_service.py` — sequential queue worker class.
- `src/test_project/ui.html` — frontend UI served at `/`.
- `assistant_reference.tar.gz` — reference archive used by the `get_reference_info` action.

Running (example):

```
HOST_SERVER_TOKEN=changeme python -m src.test_project.server --host 0.0.0.0 --port 3250 --tls --cert-file cert.pem --key-file cert.key
```

Notes / next steps:

- The current auth is a single token; consider stronger authentication before exposing to untrusted networks.
- The queue is in-memory; for persistence across restarts, add durable storage.
- Optional UI improvements: pause/resume queue, per-item failure state, and webfont loading for consistent typography.
