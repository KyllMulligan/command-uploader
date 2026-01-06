#!/usr/bin/env python3
import csv
import gzip
import json
import mimetypes
import os
import shutil
import ssl
import subprocess
import tarfile
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

# import queue_service module from local file so server can be run as a script
try:
    import importlib.util

    _qs_path = os.path.join(os.path.dirname(__file__), "services", "queue_service.py")
    spec = importlib.util.spec_from_file_location(
        "test_project.queue_service", _qs_path
    )
    _queue_service = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(_queue_service)
except Exception:
    _queue_service = None
# queue service instance (set when server.run starts)
QUEUE_SERVICE = None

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


def archive_commands(dest_dir="old_commands"):
    """Move all files from the `commands` directory into `dest_dir`.
    Preserves any .processed markers alongside their files.
    Returns a list of moved file paths (relative to cwd).
    """
    moved = []
    try:
        commands_dir = os.path.join(os.getcwd(), "commands")
        dest = os.path.abspath(dest_dir)
        if not os.path.isdir(commands_dir):
            return moved
        os.makedirs(dest, exist_ok=True)
        for fn in sorted(os.listdir(commands_dir)):
            src = os.path.join(commands_dir, fn)
            # skip directories (shouldn't be there)
            if os.path.isdir(src):
                continue
            rel = os.path.relpath(src, os.getcwd())
            try:
                dst = os.path.join(dest, fn)
                shutil.move(src, dst)
                moved.append(os.path.relpath(dst, os.getcwd()))
                # also move corresponding .processed marker if present
                marker = src + ".processed"
                if os.path.exists(marker):
                    try:
                        shutil.move(marker, dst + ".processed")
                    except Exception:
                        pass
                try:
                    log_command(
                        "archive_command",
                        {"filename": rel, "to": os.path.relpath(dst, os.getcwd())},
                    )
                except Exception:
                    pass
            except Exception:
                continue
    except Exception:
        pass
    return moved


UI_FILE = os.path.join(os.path.dirname(__file__), "static", "ui.html")

# Security log settings
SEC_DIR = os.environ.get("HOST_SECURITY_DIR", "security_logs")
SEC_CURRENT = "security.log"
SEC_ARCHIVE_DIR = "archive"


def _compress_and_move(src, dest_dir):
    try:
        os.makedirs(dest_dir, exist_ok=True)
        stamp = datetime.utcnow().strftime("%Y%m%d%H%M%S")
        dest = os.path.join(dest_dir, os.path.basename(src) + "." + stamp + ".gz")
        with open(src, "rb") as fsrc, gzip.open(dest, "wb") as fdst:
            fdst.writelines(fsrc)
        os.remove(src)
        return dest
    except Exception:
        return None


def init_security_log():
    try:
        base = os.path.abspath(SEC_DIR)
        cur = os.path.join(base, SEC_CURRENT)
        arch = os.path.join(base, SEC_ARCHIVE_DIR)
        if os.path.exists(cur):
            _compress_and_move(cur, arch)
        os.makedirs(base, exist_ok=True)
        # touch new file
        with open(cur, "a", encoding="utf-8"):
            os.utime(cur, None)
        return cur
    except Exception:
        return None


def _resolve_mac(ip):
    # attempt to resolve MAC via `ip neigh` or `arp -n`
    try:
        out = subprocess.check_output(
            ["ip", "neigh", "show", ip], stderr=subprocess.DEVNULL, text=True
        )
        # example: '192.168.86.1 dev wlp192s0 lladdr aa:bb:cc:dd:ee:ff REACHABLE'
        parts = out.split()
        if "lladdr" in parts:
            i = parts.index("lladdr")
            if i + 1 < len(parts):
                return parts[i + 1]
    except Exception:
        pass
    try:
        out = subprocess.check_output(
            ["arp", "-n", ip], stderr=subprocess.DEVNULL, text=True
        )
        # parse typical arp output
        for line in out.splitlines():
            if ip in line:
                cols = line.split()
                for c in cols:
                    if ":" in c and len(c.split(":")) == 6:
                        return c
    except Exception:
        pass
    return ""


def log_security_connection(ip):
    try:
        cur = os.path.join(os.path.abspath(SEC_DIR), SEC_CURRENT)
        ts = datetime.utcnow().isoformat() + "Z"
        mac = _resolve_mac(ip) or ""
        row = f"{ts},{ip},{mac}\n"
        with open(cur, "a", encoding="utf-8") as fh:
            fh.write(row)
    except Exception:
        pass


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        # called at connection setup time; log connecting peer
        try:
            BaseHTTPRequestHandler.setup(self)
        except Exception:
            pass
        try:
            peer = (
                self.client_address[0]
                if getattr(self, "client_address", None)
                else None
            )
            if peer:
                try:
                    log_security_connection(peer)
                except Exception:
                    pass
        except Exception:
            pass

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

        if action == "enqueue_command":
            # enqueue the payload for sequential processing by the background QueueService
            try:
                global QUEUE_SERVICE
                if QUEUE_SERVICE is None:
                    return self._send(500, {"error": "queue service not available"})
                # minimal validation
                filename = payload.get("filename")
                if not filename:
                    return self._send(400, {"error": "filename required"})
                size = QUEUE_SERVICE.enqueue(payload)
                return self._send(200, {"ok": True, "queue_size": size})
            except Exception as e:
                return self._send(500, {"error": str(e)})

        if action == "archive_commands":
            try:
                moved = archive_commands()
                return self._send(200, {"ok": True, "moved": moved})
            except Exception as e:
                return self._send(500, {"error": str(e)})

        if action in ("rotate_security_log", "init_security_log"):
            try:
                path = init_security_log()
                return self._send(200, {"ok": True, "path": path})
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

        if action == "get_reference_info":
            # return a listing of assistant_reference.tar.gz and small previews of key files
            archive = os.path.join(os.getcwd(), "assistant_reference.tar.gz")
            if not os.path.exists(archive):
                return self._send(404, {"error": "archive not found"})
            try:
                members = []
                previews = {}
                with tarfile.open(archive, "r:gz") as tf:
                    for m in tf.getmembers():
                        members.append(m.name)
                    # attempt small previews of a few useful files
                    candidates = [
                        "diagnostics/listeners.txt",
                        "diagnostics/iptables.txt",
                        "diagnostics/lshw.txt",
                        "src/test_project/server.py",
                        "src/test_project/ui.html",
                    ]
                    for cand in candidates:
                        try:
                            if cand in members:
                                ti = tf.getmember(cand)
                                f = tf.extractfile(ti)
                                if f:
                                    data = f.read(4096)
                                    try:
                                        text = data.decode("utf-8", errors="replace")
                                    except Exception:
                                        text = str(data[:512])
                                    previews[cand] = text
                        except Exception:
                            continue
                return self._send(
                    200, {"ok": True, "members": members, "previews": previews}
                )
            except Exception as e:
                return self._send(500, {"error": str(e)})

        if action == "shutdown":
            # gracefully shutdown the HTTP server from another thread
            try:

                def _shutdown():
                    try:
                        # stop background queue service first
                        global QUEUE_SERVICE
                        try:
                            if QUEUE_SERVICE is not None:
                                try:
                                    QUEUE_SERVICE.stop()
                                except Exception:
                                    pass
                        except Exception:
                            pass
                        # then shutdown the HTTPServer
                        try:
                            self.server.shutdown()
                        except Exception:
                            pass
                    except Exception:
                        pass

                t = threading.Thread(target=_shutdown, daemon=True)
                t.start()
                return self._send(200, {"ok": True, "message": "shutting down"})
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
        if self.path == "/queue":
            # return minimal queued filenames if available
            try:
                qlist = []
                try:
                    global QUEUE_SERVICE
                    if QUEUE_SERVICE is not None:
                        # copy without blocking
                        q = list(getattr(QUEUE_SERVICE, "_q").queue)
                        for it in q:
                            try:
                                if isinstance(it, dict):
                                    qlist.append(it.get("filename") or "")
                                else:
                                    qlist.append(str(it))
                            except Exception:
                                qlist.append("")
                except Exception:
                    qlist = []
                return self._send(
                    200, {"ok": True, "queue": qlist, "queue_size": len(qlist)}
                )
            except Exception as e:
                return self._send(500, {"error": str(e)})
        # serve simple static assets from the package static/ dir
        if self.path.startswith("/static/"):
            try:
                rel = self.path[len("/static/") :]
                base = os.path.join(os.path.dirname(__file__), "static")
                target = os.path.abspath(os.path.join(base, rel))
                # ensure it's under the static dir
                if not target.startswith(os.path.abspath(base)):
                    return self._send(403, {"error": "forbidden"})
                if not os.path.exists(target):
                    return self._send(404, {"error": "not found"})
                ctype, _ = mimetypes.guess_type(target)
                if not ctype:
                    ctype = "application/octet-stream"
                with open(target, "rb") as fh:
                    data = fh.read()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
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

                # include queue size if the background queue service is available
                qsize = 0
                try:
                    if QUEUE_SERVICE is not None:
                        # prefer public API
                        qsize = getattr(
                            QUEUE_SERVICE, "size", lambda: QUEUE_SERVICE._q.qsize()
                        )()
                except Exception:
                    qsize = 0

                return self._send(
                    200,
                    {"ok": True, "commands": items, "log": logs, "queue_size": qsize},
                )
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

    # initialize security log (rotate existing)
    try:
        init_security_log()
    except Exception:
        pass

    server = HTTPServer((host, port), Handler)
    # start background queue service which will process queued command submissions
    try:
        global QUEUE_SERVICE

        # processor callback expects a dict with keys similar to upload payload
        def _processor(item):
            # item expected to contain 'filename' and 'content'
            filename = item.get("filename") if isinstance(item, dict) else None
            content = item.get("content", "") if isinstance(item, dict) else ""
            if not filename:
                return
            safe = os.path.basename(filename)
            commands_dir = os.path.join(os.getcwd(), "commands")
            os.makedirs(commands_dir, exist_ok=True)
            target = os.path.abspath(os.path.join(commands_dir, safe))
            try:
                with open(target, "w", encoding="utf-8") as fh:
                    fh.write(content)
                # reuse existing processing function
                try:
                    process_uploaded_file(target)
                except Exception:
                    pass
            except Exception:
                pass

        def _logger(action, payload=None):
            try:
                log_command(action, payload)
            except Exception:
                pass

        # attach to module global so tests / other code can access
        QUEUE_SERVICE = _queue_service.QueueService(
            _processor, logger=_logger, sleep_between=1.0
        )
        QUEUE_SERVICE.start()
    except Exception:
        QUEUE_SERVICE = None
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
