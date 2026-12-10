import json
import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .service import HERE, Problem


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, desk):
        self.desk = desk
        super().__init__(("127.0.0.1", port), Handler)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def respond(self, status, data, mime="application/json; charset=utf-8"):
        body = (
            data
            if isinstance(data, bytes)
            else json.dumps(data, ensure_ascii=False).encode()
        )
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def handle_api(self, post):
        port = self.server.server_port
        allowed = (f"127.0.0.1:{port}", f"localhost:{port}")
        if self.headers.get("Host") not in allowed:
            raise Problem("Invalid workbench host.", 403)
        path = urlsplit(self.path).path
        desk = self.server.desk
        if post:
            if (
                self.headers.get("Origin")
                not in (None, *("http://" + h for h in allowed))
                or self.headers.get("X-Desk-Client") != "1"
            ):
                raise Problem("Invalid request origin or missing client header.", 403)
            size = int(self.headers.get("Content-Length", "-1"))
            if not 0 <= size <= 9 * 1024 * 1024:
                raise Problem("Request body too large or invalid content length.", 413)
            if self.headers.get_content_type() != "application/json":
                raise Problem("Expected an application/json request.", 415)
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise Problem("Expected a JSON object.")
            if path == "/api/devices":
                return self.respond(201, desk.add_device(data))
            if path == "/api/models":
                return self.respond(201, desk.add_model(data))
            if path == "/api/deployments":
                return self.respond(202, desk.deploy(data))
            m = re.fullmatch(r"/api/(devices|deployments)/([a-z0-9]+)/([a-z]+)", path)
            if m:
                resource, key, op = m.groups()
                if (resource, op) == ("devices", "settings"):
                    return self.respond(200, desk.configure_device(key, data))
                if (resource, op) == ("devices", "probe"):
                    return self.respond(200, desk.probe(key))
                if resource == "deployments" and op == "stop":
                    return self.respond(200, desk.stop(key))
                if resource == "deployments" and op == "infer":
                    return self.respond(200, desk.infer(key, data))
        else:
            if path == "/api/state":
                return self.respond(200, desk.state())
            m = re.fullmatch(r"/api/deployments/([a-z0-9]+)", path)
            if m:
                return self.respond(200, desk.detail(m.group(1)))
            if path in ("/guide.html", "/site.css"):
                name = path[1:]
                for directory in (HERE / "manual", HERE.parent / "docs"):
                    asset = directory / name
                    if asset.is_file():
                        return self.respond(200, asset.read_bytes(), mimetypes.guess_type(name)[0])
            root = (HERE / "static").resolve()
            item = (root / (path.strip("/") or "index.html")).resolve()
            if item.is_relative_to(root) and item.is_file():
                return self.respond(
                    200,
                    item.read_bytes(),
                    mimetypes.guess_type(str(item))[0] or "application/octet-stream",
                )
        raise Problem("Resource not found.", 404)

    def dispatch(self, post):
        try:
            self.handle_api(post)
        except Problem as exc:
            self.respond(exc.status, {"error": str(exc)})
        except (ValueError, UnicodeError):
            self.respond(400, {"error": "Malformed request."})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            import traceback

            traceback.print_exc()
            self.respond(500, {"error": "The request failed. Check the workbench terminal for details."})

    def do_GET(self):
        self.dispatch(False)

    def do_POST(self):
        self.dispatch(True)
