"""One command check: tests, then headless Chrome over every page state.

python scripts/verify.py            tests + screenshots in data/captures/
python scripts/verify.py --no-tests screenshots only
"""

import argparse
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "src"))
import service
import web

OUT = ROOT / "data" / "captures"
STATES = {"write": ("full", "write"), "questions": ("full", "questions"), "sent": ("full", "sent"), "sealing": ("full", "sealing"),
          "setup": ("setup", "setup"), "healthy": ("full", "setup"), "empty": ("empty", "write")}
SIZES = {"desktop": "1200,1500", "phone": "500,1600"}


def chrome() -> str | None:
    found = shutil.which("chrome") or shutil.which("chromium") or shutil.which("google-chrome")
    for path in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                 r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"):
        found = found or (path if Path(path).exists() else None)
    return found


def run_chrome(browser: str, profile: str, *args: str) -> str:
    return subprocess.run(  # window-ok
        [browser, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={profile}",
         "--virtual-time-budget=5000", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60).stdout


def problems(dom: str, name: str) -> list[str]:
    found = []
    if 'data-ready="1"' not in dom:
        found.append(f"{name}: page never finished loading")
    if 'data-overflow="true"' in dom:
        found.append(f"{name}: scrolls sideways")
    if "Page error:" in dom:
        found.append(f"{name}: error banner")
    return found


def capture() -> list[str]:
    browser = chrome()
    if not browser:
        return ["Chrome not found"]
    OUT.mkdir(parents=True, exist_ok=True)
    failures = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        app = service.App(config_path=Path(temp) / "config.yaml", root=Path(temp))
        httpd = web.make_server(app, 0)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}/"
        try:
            for state, (data, tab) in STATES.items():
                url = f"{base}?fixture={data}#{tab}"
                for size, window in SIZES.items():
                    name = f"{state}-{size}"
                    shot = OUT / f"{name}.png"
                    shot.unlink(missing_ok=True)
                    dom = run_chrome(browser, f"{temp}/chrome", f"--window-size={window}", "--dump-dom", url)
                    run_chrome(browser, f"{temp}/chrome", f"--window-size={window}", f"--screenshot={shot}", url)
                    failures += problems(dom, name)
                    if not shot.exists():
                        failures.append(f"{name}: no screenshot")
        finally:
            httpd.shutdown()
            httpd.server_close()
    return failures


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-tests", action="store_true")
    args = parser.parse_args()
    started = time.monotonic()
    failures = []
    if not args.no_tests:
        if subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ROOT).returncode:  # window-ok
            failures.append("tests failed")
    failures += capture()
    for line in failures:
        print("FAIL", line)
    print(f"VERIFY {'FAIL' if failures else 'PASS'} in {time.monotonic() - started:.1f}s (screenshots: {OUT})")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
