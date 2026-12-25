"""Loopback-only Voice Score Kit UI and portable HTML reports."""
import argparse
from datetime import datetime, timezone
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
import webbrowser

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent
MIB = 1024 * 1024
FILES = {
    "source": ("dry.wav", 64), "candidate": ("candidate.wav", 64),
    "target": ("target.wav", 64), "model": ("model.pth", 512),
    "hubert": ("hubert_base.pt", 256), "rmvpe": ("rmvpe.pt", 256),
    "log": ("telemetry.jsonl", 16),
}


@lru_cache
def asset(name):
    return (ROOT / "web" / name).read_text(encoding="utf8")


def page(data=None):
    live = data is None
    template = asset("page.html")
    for key, body in (("STYLE", asset("style.css")), ("LANG", asset("lang.js")),
                      ("DISPLAY", asset("display.js")), ("MODE", "live" if live else "offline"),
                      ("FORM", asset("form.html") if live else ""),
                      ("INPUT", asset("input.js") if live else "")):
        template = template.replace("{{" + key + "}}", body)
    # Never interpolate user names, raw samples, model data, or executable markup.
    payload = json.dumps(data, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    return template.replace("{{DATA}}", payload)


def report_html(report, waves):
    return page({"report": report, "waves": waves, "time": datetime.now(timezone.utc).isoformat()})


def weights_dir():
    for path in (ROOT / "pretrain", ROOT.parent / ".runtime/offline/resources/pretrain"):
        if all((path / FILES[k][0]).is_file() for k in ("hubert", "rmvpe")):
            return path
    return None


def receive(stream, folder, length, sizes, allowed):
    """Read only named roles, sequentially, into a bounded temporary directory."""
    if not isinstance(sizes, dict) or not sizes.keys() <= allowed:
        raise ValueError("files")
    if any(type(n) is not int or not 0 < n <= FILES[k][1] * MIB for k, n in sizes.items()):
        raise ValueError("size")
    if length != sum(sizes.values()):
        raise ValueError("size")
    files = {}
    for role, remaining in sizes.items():
        path = folder / FILES[role][0]
        with path.open("xb") as f:
            while remaining:
                chunk = stream.read(min(remaining, MIB))
                if not chunk:
                    raise ValueError("size")
                f.write(chunk)
                remaining -= len(chunk)
        files[role] = path
    return files


def render(folder, files, device):
    if device not in ("cpu", "cuda", "auto") or not {"source", "model"} <= files.keys():
        raise ValueError("model")
    extra = {"hubert", "rmvpe"} & files.keys()
    if extra and len(extra) != 2:
        raise ValueError("weights")
    pretrain = folder if extra else weights_dir()
    if not pretrain:
        raise ValueError("weights")
    output = folder / "target.wav"
    cmd = [sys.executable, "-IB", str(ROOT / "voice_reference.py"), str(files["source"]),
           str(files["model"]), str(pretrain), str(output), "--device", device]
    proc = subprocess.run(cmd, cwd=folder, capture_output=True, timeout=900,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode:
        error = proc.stderr.decode("utf8", errors="replace")
        for match, code in (("requirements-target", "deps"), ("CUDA unavailable", "cuda"),
                            ("out of memory", "memory"), ("Unexpected hubert", "weights"),
                            ("Unexpected rmvpe", "weights"), ("mono 48 kHz", "audio")):
            if match in error:
                raise ValueError(code)
        raise ValueError("render")
    return output.read_bytes()


def analyze(files, opt, demo):
    if __package__:
        from .score_kit import score_files
    else:
        from score_kit import score_files
    pair = opt.get("mode") == "pair"
    roles = ("source", "candidate") if pair else ("source", "target", "candidate")
    if not demo and (not set(roles) <= files.keys() or pair and "target" in files):
        raise ValueError("files")
    gmac = opt.get("gmac")
    if gmac is not None and (type(gmac) not in (int, float) or not 0 < gmac < 1e8):
        raise ValueError("cost")
    block = opt.get("block", 200)
    if type(block) is not int or block not in range(40, 1001, 40):
        raise ValueError("cost")
    waves = {}
    report = score_files([] if demo else [files[k] for k in roles], synthetic=demo, pair=pair,
                         aligned_target=opt.get("aligned") is True, telemetry=files.get("log"),
                         mac=None if gmac is None else round(gmac * 1e9), block_ms=block,
                         replay=opt.get("replay") is True, waveforms=waves)
    data = {"report": report, "waves": waves, "time": datetime.now(timezone.utc).isoformat()}
    return json.dumps({**data, "html": page(data)}, allow_nan=False).encode()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, data=b"", mime="text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; "
                         "style-src 'unsafe-inline'; connect-src 'self'; img-src data:; frame-ancestors 'none'; "
                         "base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("Host") != self.server.address or self.path != "/":
            return self.reply(404)
        self.reply(200, page().encode(), "text/html; charset=utf-8")

    def do_POST(self):
        if (self.headers.get("Host") != self.server.address
                or self.headers.get("Origin") != "http://" + self.server.address
                or not secrets.compare_digest(self.headers.get("X-Key", "").encode(), self.server.key.encode())):
            return self.reply(403)
        if self.path == "/status":
            return self.reply(200, b"1" if weights_dir() else b"0")
        if self.path not in ("/render", "/score", "/demo"):
            return self.reply(404)
        if not self.server.busy.acquire(blocking=False):
            return self.reply(409, b"busy")
        try:
            self.connection.settimeout(120)
            opt = json.loads(self.headers.get("X-Options", "{}"))
            if not isinstance(opt, dict) or self.headers.get("Transfer-Encoding"):
                raise ValueError("files")
            allowed = {"/score": {"source", "candidate", "target", "log"},
                       "/render": {"source", "model", "hubert", "rmvpe"}, "/demo": set()}
            with tempfile.TemporaryDirectory(prefix="voice-score-") as tmp:
                folder = Path(tmp)
                files = receive(self.rfile, folder, int(self.headers.get("Content-Length", "0")),
                                opt.get("sizes", {}), allowed[self.path])
                if self.path == "/render":
                    data, mime = render(folder, files, opt.get("device")), "audio/wav"
                else:
                    data, mime = analyze(files, opt, self.path == "/demo"), "application/json"
        except (BrokenPipeError, ConnectionResetError):
            return
        except subprocess.TimeoutExpired:
            return self.reply(408, b"timeout")
        except Exception as exc:
            message = str(exc)
            code = message if message in ("files", "size", "model", "weights", "audio", "render", "deps",
                                          "memory", "cuda", "cost") else "audio"
            if isinstance(exc, ImportError):
                code = "base"
            elif any(x in message for x in ("stream", "telemetry", "timing", "replay")):
                code = "telemetry"
            elif "spectral change" in message:
                code = "sameTarget"
            return self.reply(400, code.encode())
        finally:
            self.server.busy.release()
        self.reply(200, data, mime)


def make_server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.key = secrets.token_urlsafe(32)
    httpd.address = "127.0.0.1:" + str(httpd.server_port)
    httpd.busy = threading.Lock()
    return httpd


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    with make_server() as server:
        url = "http://" + server.address + "/#" + server.key
        print("Voice Score Kit   |   Ctrl+C to stop\n" + url, flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
