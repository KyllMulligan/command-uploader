#!/usr/bin/env python3
import csv
import gzip
import json
import os
import ssl
import subprocess
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

TOKEN = os.environ.get("HOST_SERVER_TOKEN", "changeme")

LOG_FILE = os.environ.get("HOST_SERVER_LOG", ".command_log.csv")

# max bytes before rotating/compressing the log
MAX_LOG_SIZE = int(os.environ.get("HOST_SERVER_MAX_LOG_BYTES", str(1_048_576)))


def rotate_log_if_needed():
    try:
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > MAX_LOG_SIZE:
            stamp = datetime.utcnow().strftime("%Y%m%d%H%M%S")
            dest = LOG_FILE + "." + stamp + ".gz"
            with open(LOG_FILE, "rb") as src, gzip.open(dest, "wb") as dst:
                dst.writelines(src)
            # truncate the original log
            open(LOG_FILE, "w").close()
    except Exception:
        pass


def log_command(action, payload=None):
    try:
        ts = datetime.utcnow().isoformat() + "Z"
        detail = ""
        if isinstance(payload, dict):
            detail = payload.get("filename") or payload.get("path") or ""
            if not detail:
                # avoid logging large content fields
                small = {
                    k: v for k, v in payload.items() if k not in ("content", "token")
                }
                try:
                    detail = json.dumps(small, ensure_ascii=False)
                except Exception:
                    detail = str(small)
        row = [ts, action or "", detail]
        with open(LOG_FILE, "a", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(row)
    except Exception:
        pass


def process_uploaded_file(path):
    try:
        # simple processing: create a .processed marker with timestamp
        marker = path + ".processed"
        with open(marker, "w", encoding="utf-8") as fh:
            fh.write(datetime.utcnow().isoformat() + "Z")
        # log that processing occurred
        log_command("processed", {"filename": os.path.relpath(path, os.getcwd())})
    except Exception:
        pass


UI_FILE = os.path.join(os.path.dirname(__file__), "ui.html")


class Handler(BaseHTTPRequestHandler):
    def _auth(self, payload):
        token = payload.get("token") if isinstance(payload, dict) else None
        if not token:
            token = self.headers.get("X-Token")
        return token == TOKEN

    def _send(self, code, obj):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(obj).encode())

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode() or "{}")
        except Exception:
            return self._send(400, {"error": "invalid json"})

        if not self._auth(payload):
            return self._send(403, {"error": "unauthorized"})

        action = payload.get("action")
        # Log the received command (timestamp, action)
        try:
            log_command(action, payload)
        except Exception:
            pass

        if action == "read_file":
            path = payload.get("path")
            if not path:
                return self._send(400, {"error": "path required"})
            try:
                with open(path, "r") as f:
                    data = f.read()
                return self._send(200, {"ok": True, "content": data})
            except Exception as e:
                return self._send(500, {"error": str(e)})

        if action == "edit_file":
            path = payload.get("path")
            content = payload.get("content", "")
            if not path:
                return self._send(400, {"error": "path required"})
            base = os.path.abspath(os.getcwd())
            target = os.path.abspath(path)
            if not target.startswith(base):
                return self._send(403, {"error": "path outside workspace not allowed"})
            try:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, "w") as f:
                    f.write(content)
                return self._send(200, {"ok": True})
            except Exception as e:
                return self._send(500, {"error": str(e)})

        if action == "upload_command":
            filename = payload.get("filename")
            content = payload.get("content", "")
            if not filename:
                return self._send(400, {"error": "filename required"})
            safe = os.path.basename(filename)
            commands_dir = os.path.join(os.getcwd(), "commands")
            target = os.path.abspath(os.path.join(commands_dir, safe))
            if not target.startswith(os.path.abspath(os.getcwd())):
                return self._send(403, {"error": "path outside workspace not allowed"})
            try:
                os.makedirs(commands_dir, exist_ok=True)
                with open(target, "w", encoding="utf-8") as f:
                    f.write(content)
                try:
                    process_uploaded_file(target)
                except Exception:
                    pass
                return self._send(
                    200, {"ok": True, "path": os.path.relpath(target, os.getcwd())}
                )
            except Exception as e:
                return self._send(500, {"error": str(e)})

        if action == "list_files":
            files = []
            for root, dirs, filenames in os.walk(os.getcwd()):
                for fn in filenames:
                    files.append(os.path.relpath(os.path.join(root, fn), os.getcwd()))
            return self._send(200, {"ok": True, "files": files})

        if action == "run_tests":
            try:
                p = subprocess.run(
                    ["bash", "run_tests.sh"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    cwd=os.getcwd(),
                    timeout=120,
                )
                return self._send(
                    200, {"ok": True, "output": p.stdout, "returncode": p.returncode}
                )
            except Exception as e:
                return self._send(500, {"error": str(e)})

        return self._send(400, {"error": "unknown action"})

    def log_message(self, format, *args):
        return

    def do_GET(self):
        # serve a simple UI file at /
        if self.path in ("/", "/ui.html"):
            try:
                with open(UI_FILE, "rb") as fh:
                    data = fh.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except Exception as e:
                return self._send(500, {"error": str(e)})
        if self.path == "/status":
            try:
                # list commands and processed markers
                commands_dir = os.path.join(os.getcwd(), "commands")
                items = []
                if os.path.isdir(commands_dir):
                    for fn in sorted(os.listdir(commands_dir)):
                        if fn.endswith(".processed"):
                            continue
                        path = os.path.join(commands_dir, fn)
                        processed = False
                        processed_at = None
                        marker = path + ".processed"
                        if os.path.exists(marker):
                            processed = True
                            try:
                                with open(marker, "r", encoding="utf-8") as fh:
                                    processed_at = fh.read().strip()
                            except Exception:
                                processed_at = None
                        items.append(
                            {
                                "filename": fn,
                                "processed": processed,
                                "processed_at": processed_at,
                            }
                        )

                # tail the log
                logs = []
                try:
                    if os.path.exists(LOG_FILE):
                        with open(LOG_FILE, "r", encoding="utf-8") as fh:
                            lines = fh.read().splitlines()
                            logs = lines[-5:]
                except Exception:
                    logs = []

                return self._send(200, {"ok": True, "commands": items, "log": logs})
            except Exception as e:
                return self._send(500, {"error": str(e)})

        return self._send(404, {"error": "not found"})


def run(host="127.0.0.1", port=8000, tls=False, certfile=None, keyfile=None):
    # rotate/compress log if it has grown too large
    try:
        rotate_log_if_needed()
    except Exception:
        pass

    # record server start in the log
    try:
        log_command("start", {"host": host, "port": port})
    except Exception:
        pass

    server = HTTPServer((host, port), Handler)
    if tls:
        try:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(certfile, keyfile)
            server.socket = context.wrap_socket(server.socket, server_side=True)
            print(f"Listening with TLS on {host}:{port}")
        except Exception as e:
            print("Failed to enable TLS:", e)
            raise
    else:
        print(f"Listening on {host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--host", default=os.environ.get("HOST_SERVER_HOST", "127.0.0.1"))
    p.add_argument(
        "--port", default=int(os.environ.get("HOST_SERVER_PORT", "8000")), type=int
    )
    p.add_argument("--tls", action="store_true", help="Enable TLS (HTTPS)")
    p.add_argument(
        "--cert-file",
        default=os.environ.get("HOST_SERVER_CERT", "cert.pem"),
        help="Path to cert file",
    )
    p.add_argument(
        "--key-file",
        default=os.environ.get("HOST_SERVER_KEY", "key.pem"),
        help="Path to key file",
    )
    args = p.parse_args()
    run(
        args.host,
        args.port,
        tls=args.tls,
        certfile=args.cert_file,
        keyfile=args.key_file,
    )
