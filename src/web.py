"""CapsuleMail web app: one page on http://localhost:8480/, loopback only.

python src/web.py            serve (and send due letters while running)
python src/web.py --launch   start it in the background and open the page
python src/web.py --stop     stop the running app
python src/web.py --check    exit 0 when it is answering
python src/web.py --ensure   start it unless it was stopped on purpose (the watchdog)
python src/web.py --autostart on|off   start at logon and check every 5 minutes
python src/web.py --test-email   send one test email with the saved details
"""

import argparse
import json
import logging
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
# Taken before the app's own modules load, so a save during startup still restarts it.
STARTED = {path: path.stat().st_mtime for path in Path(__file__).parent.glob("*.py")}
import autostart
import service

PORT = 8480
STOPPED = service.ROOT / "data" / "stopped"
SRC = Path(__file__).parent
STATIC = SRC / "static"
LOGS = service.ROOT / "data" / "logs"
TYPES = {"index.html": "text/html", "app.css": "text/css", "app.js": "text/javascript", "favicon.svg": "image/svg+xml"}
CSP = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
SEND_EVERY = 3600
BOOT_ID = secrets.token_hex(4)

log = logging.getLogger("capsulemail")


def stamp(sha: str, when: datetime, now: datetime) -> str:
    """"<sha> <h:mmam/pm>", with the date first when it is not today."""
    day = "" if when.date() == now.date() else f"{when:%d/%m/%Y} "
    return f"{sha} {day}{when.hour % 12 or 12}:{when:%M}{'am' if when.hour < 12 else 'pm'}"


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=service.ROOT, capture_output=True, text=True, timeout=5,
        creationflags=autostart.NO_WINDOW,
    ).stdout.strip()


def build_line() -> str:
    try:
        sha, committed = _git("log", "-1", "--format=%h %ct").split()
        if _git("status", "--porcelain", "--untracked-files=no"):
            sha += "+dirty"
    except (OSError, ValueError, subprocess.SubprocessError):
        return "unknown"
    return stamp(sha, datetime.fromtimestamp(int(committed)), datetime.now())


def fixture(name: str) -> dict:
    """Invented data for every display state: ?fixture=full, empty or setup."""
    def letter(subject, days, sent=False):
        return {"id": f"fixture-SEND-{days}.md", "subject": subject, "days": days, "sent": sent,
                "send_date": (date.today() + timedelta(days=days)).isoformat()}
    letters = [] if name == "empty" else [
        letter("Did you finish the big project?", 30),
        letter("A very long subject line that keeps going to prove the list wraps cleanly on a phone screen", 365),
        letter("Five years on", 1826),
        letter("Hello from last year", -40, True),
    ]
    settings = {"provider": "gmail", "email": "you@example.com", "recipient": "you@example.com",
                "has_password": True, "ready": True, "letters_dir": "data/letters"}
    if name == "setup":
        settings.update(email="", recipient="", has_password=False, ready=False)
    ok = name != "setup"
    health = {"login": {"ok": True, "at": time.time(), "error": ""} if ok else None,
              "tested": time.time() if ok else None, "autostart": ok, "folder": True}
    return {"letters": letters, "settings": settings, "health": health, "failure": "", "fixture": name}


def state(app: service.App, token: str, name: str = "") -> dict:
    if name:
        data = fixture(name)
    else:
        data = {"letters": app.letters(), "settings": app.settings(), "health": app.health(),
                "failure": app.last_failure(), "fixture": ""}
    return {"schema_version": 1, "generated_at": datetime.now().isoformat(timespec="seconds"),
            "boot_id": BOOT_ID, "token": token, **data}


def make_server(app: service.App, port: int) -> ThreadingHTTPServer:
    token = secrets.token_urlsafe(24)
    build = build_line()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _reply(self, status, body, kind="application/json"):
            if isinstance(body, (dict, list)):
                body = json.dumps(body)
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            if status >= 400:
                log.warning("EVENT=access status=%s method=%s path=%s ip=%s", status, self.command,
                            urllib.parse.urlsplit(self.path).path, self.client_address[0])
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(data)

        def _local(self) -> bool:
            port_now = self.server.server_address[1]
            allowed = {f"localhost:{port_now}", f"127.0.0.1:{port_now}", f"[::1]:{port_now}"}
            origin = self.headers.get("Origin")
            return self.headers.get("Host") in allowed and (
                not origin or origin.removeprefix("http://") in allowed)

        def do_GET(self):
            if not self._local():
                return self._reply(403, {"error": "Refused."})
            url = urllib.parse.urlsplit(self.path)
            query = dict(urllib.parse.parse_qsl(url.query))
            name = url.path.lstrip("/") or "index.html"
            try:
                if url.path == "/state.json":
                    return self._reply(200, state(app, token, query.get("fixture", "")))
                if url.path == "/api/build":
                    return self._reply(200, {"line": build, "boot_id": BOOT_ID})
                if url.path == "/api/letter":
                    return self._reply(200, app.read_letter(query.get("id", "")))
                if url.path == "/api/draft":
                    return self._reply(200, app.draft_form())
                if url.path == "/api/compose":
                    return self._reply(200, app.read_compose())
                if name in TYPES:
                    return self._reply(200, (STATIC / name).read_bytes(), TYPES[name])
            except ValueError as error:
                return self._reply(400, {"error": str(error)})
            except OSError as error:
                log.error("read failed: %s", error)
                return self._reply(500, {"error": "Could not read your letters."})
            return self._reply(404, {"error": "Not found."})

        def do_POST(self):
            sent = self.headers.get("X-Token", "")
            if not self._local() or not secrets.compare_digest(sent.encode(), token.encode()):
                return self._reply(403, {"error": "Refused. Reload the page and try again."})
            try:
                length = int(self.headers.get("Content-Length", 0))
                if length > 200_000:
                    return self._reply(413, {"error": "That letter is too long."})
                body = json.loads(self.rfile.read(length) or b"{}")
                path = urllib.parse.urlsplit(self.path).path
                reply = {"ok": True}
                if path == "/api/quit" and getattr(self.server, "allow_quit", False):
                    self._reply(200, {"ok": True})
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                    return None
                if path == "/api/letters":
                    app.create_letter(body.get("subject"), body.get("body"), body.get("send_date"),
                                      compose_id=body.get("compose_id") or "")
                elif path == "/api/compose":
                    reply = app.save_compose_edit(body.get("base_id") or "", body.get("subject"),
                                                  body.get("body"), body.get("send_date"))
                elif path == "/api/draft":
                    app.save_draft(body.get("answers"))
                elif path == "/api/cancel":
                    app.cancel_letter(body.get("id", ""))
                elif path == "/api/check":
                    app.check_login()
                elif path == "/api/test":
                    app.send_test()
                elif path == "/__log":
                    log.warning("[app-error] %s", str(body.get("message", ""))[:500])
                else:
                    return self._reply(404, {"error": "Not found."})
            except service.StaleDraft as error:  # before ValueError: a newer draft exists, nothing was written
                return self._reply(409, {"error": str(error)})
            except (ValueError, AttributeError) as error:
                return self._reply(400, {"error": str(error)})
            except OSError as error:
                log.error("write failed: %s", error)
                return self._reply(500, {"error": "Could not save. See data/logs/web.log."})
            return self._reply(200, reply)

    class Server(ThreadingHTTPServer):
        allow_reuse_address = os.name != "nt"  # on Windows reuse lets two servers share a port
        daemon_threads = True

    httpd = Server(("127.0.0.1", port), Handler)
    httpd.token = token
    return httpd


class _V6Server(ThreadingHTTPServer):
    address_family = socket.AF_INET6
    daemon_threads = True


def serve_v6(httpd) -> None:
    """Also answer on ::1, so http://localhost never stalls trying it first."""
    try:
        extra = _V6Server(("::1", httpd.server_address[1]), httpd.RequestHandlerClass)
    except OSError:
        return
    threading.Thread(target=extra.serve_forever, daemon=True).start()


def _request(path: str, data: bytes | None = None, headers: dict | None = None):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=data, headers=headers or {})
    with opener.open(request, timeout=3) as response:
        return json.loads(response.read())


def running() -> bool:
    try:
        return "boot_id" in _request("/api/build")
    except (OSError, ValueError):
        return False


def stop() -> bool:
    """Ask the running app to quit. True when nothing is left answering."""
    if not running():
        return True
    try:
        token = _request("/state.json?fixture=empty")["token"]
        _request("/api/quit", b"{}", {"X-Token": token})
    except (OSError, ValueError):
        pass
    for _ in range(50):
        if not running():
            return True
        time.sleep(0.1)
    return False


def watched_files() -> dict:
    return {path: path.stat().st_mtime for path in SRC.glob("*.py")}


def watch_and_restart(httpd, before_exit) -> None:
    """Restart on a code change once it compiles. Static files need no restart."""
    seen = STARTED
    while True:
        time.sleep(1.5)
        now = watched_files()
        if now == seen:
            continue
        seen = now
        try:
            for path in now:
                compile(path.read_bytes(), str(path), "exec")
        except (SyntaxError, OSError) as error:
            log.error("not restarting: %s", error)
            continue
        before_exit()
        httpd.restart = True
        httpd.shutdown()
        return


def send_loop(app, halt) -> None:
    while not halt.is_set():
        try:
            app.check_login(max_age=23 * 3600)
            app.send_due()
        except Exception:  # noqa: BLE001 - the sender must outlive one bad letter or config
            log.exception("sending failed")
        halt.wait(SEND_EVERY)


def serve(args) -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=LOGS / "web.log", level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if sys.stdout is None:  # pythonw
        sys.stdout = sys.stderr = open(LOGS / "web-console.log", "a", encoding="utf-8", buffering=1)
    app = service.App()
    if not stop():
        print(f"Port {PORT} is busy and could not be freed.")
        return 1
    try:
        httpd = make_server(app, PORT)
    except OSError as error:
        log.error("cannot listen on %s: %s", PORT, error)
        print(f"Cannot listen on port {PORT}: {error}")
        return 1
    httpd.restart = False
    httpd.allow_quit = True
    STOPPED.unlink(missing_ok=True)

    def quit_app():
        mark_stopped()
        httpd.shutdown()
    serve_v6(httpd)
    halt = threading.Event()
    threading.Thread(target=send_loop, args=(app, halt), daemon=True).start()
    import tray
    remove_tray = tray.start(f"http://localhost:{PORT}/", quit_app, log.info)
    if not args.no_watch:
        threading.Thread(target=watch_and_restart, args=(httpd, remove_tray), daemon=True).start()
    log.info("serving on %s, build %s", PORT, build_line())
    print(f"CapsuleMail: http://localhost:{PORT}/")
    httpd.serve_forever()
    halt.set()
    with app.lock:  # let a send in progress finish and be marked
        pass
    httpd.server_close()
    if httpd.restart:
        subprocess.Popen([sys.executable, str(SRC / "web.py")], cwd=service.ROOT,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        remove_tray()
    return 0


def launch(open_page: bool) -> int:
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = str(pythonw if pythonw.exists() else sys.executable)
    if not stop():
        return 1
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([exe, str(SRC / "web.py")], cwd=service.ROOT, creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        if running():
            if open_page:
                webbrowser.open(f"http://localhost:{PORT}/")
            return 0
        time.sleep(0.1)
    return 1


def mark_stopped() -> None:
    """A deliberate stop: the watchdog leaves it alone until the next start."""
    STOPPED.parent.mkdir(parents=True, exist_ok=True)
    STOPPED.touch()


def ensure() -> int:
    return 0 if STOPPED.exists() or running() else launch(False)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="CapsuleMail web app")
    for flag in ("--launch", "--no-browser", "--no-watch", "--stop", "--check", "--ensure"):
        parser.add_argument(flag, action="store_true")
    parser.add_argument("--autostart", choices=("on", "off"))
    parser.add_argument("--test-email", action="store_true")
    args = parser.parse_args(argv)
    if args.test_email:
        try:
            service.App().send_test()
        except ValueError as error:
            print(error)
            return 1
        print("test email sent")
        return 0
    if args.autostart:
        autostart.enable() if args.autostart == "on" else autostart.disable()
        print(f"autostart {args.autostart}")
        return 0
    if args.ensure:
        return ensure()
    if args.check:
        ok = running()
        print("answering" if ok else "not running")
        return 0 if ok else 1
    if args.stop:
        mark_stopped()
        return 0 if stop() else 1
    if args.launch:
        return launch(not args.no_browser)
    return serve(args)


if __name__ == "__main__":
    sys.exit(main())
