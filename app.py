"""Start the local officer workbench or run a sample through the command line."""
import argparse
import json
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Timer
from urllib.parse import urlsplit

from assistant_chat import answer
from triage import DOCS, OBS, POLICY, ROOT, SAMPLES, run

MOCK_FILES = json.loads((ROOT / "mock_documents" / "manifest.json").read_text(encoding="utf-8"))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # Keep synthetic case content and identifiers out of access logs.

    def send_bytes(self, status, media, data):
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, status, data):
        self.send_bytes(status, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False).encode())

    def allowed_host(self):
        port = self.server.server_port
        return self.headers.get("Host") in {f"localhost:{port}", f"127.0.0.1:{port}"}

    def do_GET(self):
        if not self.allowed_host():
            return self.send_json(403, {"error": "Local access only."})
        path = urlsplit(self.path).path
        if path == "/api/samples":
            return self.send_json(200, {"mock_documents": MOCK_FILES, "samples": SAMPLES, "policy": POLICY, "documents": DOCS, "observations": OBS})
        files = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
                 "/style.css": ("style.css", "text/css")}
        files["/documents.js"] = ("documents.js","text/javascript")
        files["/mock-documents.zip"] = ("mock-documents.zip","application/zip")
        for mock in MOCK_FILES:
            files[mock["url"]] = ("mock_documents/" + mock["file"], "image/png")
        if path not in files:
            return self.send_json(404, {"error": "Not found."})
        name, mime = files[path]
        self.send_bytes(200, mime + ("; charset=utf-8" if mime.startswith("text/") else ""), (ROOT / name).read_bytes())

    def do_POST(self):
        if urlsplit(self.path).path not in ("/api/triage", "/api/chat"):
            return self.send_json(404, {"error": "Not found."})
        origin = self.headers.get("Origin")
        if not self.allowed_host() or (origin and origin != "http://" + self.headers["Host"]):
            return self.send_json(403, {"error": "Local access only."})
        if self.headers.get_content_type() != "application/json":
            return self.send_json(415, {"error": "Use application/json."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 65536:
                return self.send_json(413, {"error": "Expected a JSON request up to 64 KiB."})
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict) or "case" not in body:
                raise ValueError("A case object is required.")
            result = answer(body) if urlsplit(self.path).path == "/api/chat" else run(body["case"], body.get("provider", "rules"))
        except (TypeError, ValueError) as err:
            return self.send_json(400, {"error": str(err)})
        self.send_json(200, result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--case", type=int, choices=range(1, len(SAMPLES) + 1))
    group.add_argument("--input", type=Path, help="A UTF-8 synthetic claim JSON object")
    parser.add_argument("--provider", choices=("rules", "openai", "ollama"), default="rules")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    try:
        if args.case or args.input:
            case = SAMPLES[args.case - 1]["case"] if args.case else json.loads(args.input.read_text(encoding="utf-8-sig"))
            print(json.dumps(run(case, args.provider), indent=2, ensure_ascii=True))
            return
        with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
            url = f"http://127.0.0.1:{server.server_port}/"
            print(f"Claim Desk: {url}  (Ctrl+C to stop)", flush=True)
            if not args.no_browser:
                Timer(0.4, webbrowser.open, args=(url,)).start()
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError) as err:
        sys.exit(str(err))


if __name__ == "__main__":
    main()

