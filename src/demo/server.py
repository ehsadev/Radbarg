"""Loopback HTTP adapter for the single-user portfolio demo."""

import argparse
import json
import logging
import mimetypes
import os
import shutil
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from dotenv import load_dotenv

from demo import MAX_PDF_BYTES, DemoError, DemoService

STATIC = Path(__file__).with_name("static")
Progress = Callable[[str], None]
Operation = Callable[[Progress], object]
logger = logging.getLogger(__name__)


class RequestError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class Jobs:
    def __init__(self, worker: ThreadPoolExecutor) -> None:
        self.worker = worker
        self.lock = Lock()
        self.records: dict[str, dict[str, Any]] = {}

    def start(self, operation: Operation) -> str:
        with self.lock:
            if any(record["status"] == "running" for record in self.records.values()):
                raise RequestError(409, "یک عملیات در حال اجراست.")
            if len(self.records) >= 32:
                del self.records[next(iter(self.records))]
            key = uuid4().hex
            self.records[key] = {"status": "running", "stages": []}
        self.worker.submit(self._run, key, operation)
        return key

    def _run(self, key: str, operation: Operation) -> None:
        def progress(stage: str) -> None:
            with self.lock:
                stages = self.records[key]["stages"]
                if stage not in stages:
                    stages.append(stage)

        update: dict[str, Any]
        try:
            result = operation(progress)
        except DemoError as exc:
            update = {
                "status": "error",
                "error": {"code": exc.code, "message": str(exc)},
            }
        except Exception as exc:
            logger.error("Demo job failed (%s)", type(exc).__name__)
            update = {
                "status": "error",
                "error": {
                    "code": "internal_error",
                    "message": "اجرای عملیات ناموفق بود.",
                },
            }
        else:
            update = {"status": "done", "result": result}
        with self.lock:
            self.records[key].update(update)

    def get(self, key: str) -> dict[str, Any]:
        with self.lock:
            if key not in self.records:
                raise RequestError(404, "عملیات پیدا نشد.")
            record = self.records[key]
            return {**record, "stages": list(record["stages"])}


def make_handler(
    service: DemoService, jobs: Jobs, sample: Path
) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def setup(self) -> None:
            super().setup()
            self.connection.settimeout(15)

        def log_message(self, format: str, *args: object) -> None:
            pass

        def _check_origin(self) -> None:
            port = cast(ThreadingHTTPServer, self.server).server_port
            allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin")
            if (
                host not in allowed_hosts
                or (origin is not None and origin != f"http://{host}")
                or self.headers.get("Sec-Fetch-Site") == "cross-site"
            ):
                raise RequestError(403, "درخواست خارج از محیط محلی پذیرفته نمی‌شود.")

        def _headers(self, status: int, media: str, size: int) -> None:
            self.send_response(status)
            self.send_header("Content-Type", media)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; "
                "style-src 'self' https://fonts.googleapis.com; "
                "font-src 'self' https://fonts.gstatic.com; "
                "img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; "
                "form-action 'self'; object-src 'none'",
            )
            self.end_headers()

        def _json(self, status: int, value: object) -> None:
            payload = json.dumps(value, ensure_ascii=False).encode()
            self._headers(status, "application/json; charset=utf-8", len(payload))
            self.wfile.write(payload)

        def _file(self, path: Path) -> None:
            if not path.is_file():
                raise RequestError(404, "فایل پیدا نشد.")
            media = mimetypes.guess_type(path)[0] or "application/octet-stream"
            if path.suffix == ".js":
                media = "text/javascript; charset=utf-8"
            elif media in {"text/html", "text/css"}:
                media += "; charset=utf-8"
            with path.open("rb") as stream:
                self._headers(200, media, os.fstat(stream.fileno()).st_size)
                shutil.copyfileobj(stream, self.wfile)

        def _body(self, media: str, limit: int) -> bytes:
            if self.headers.get_content_type() != media:
                raise RequestError(415, "نوع دادهٔ ارسالی پشتیبانی نمی‌شود.")
            length = self.headers.get("Content-Length", "")
            if not length.isascii() or not length.isdecimal() or len(length) > 12:
                raise RequestError(411, "اندازهٔ درخواست مشخص نیست.")
            size = int(length)
            if size > limit:
                raise RequestError(413, "اندازهٔ درخواست بیش از حد مجاز است.")
            body = self.rfile.read(size)
            if len(body) != size:
                raise RequestError(400, "درخواست ناقص است.")
            return body

        def _payload(self) -> dict[str, Any]:
            try:
                body = json.loads(self._body("application/json", 32_768))
            except (ValueError, RecursionError) as exc:
                raise RequestError(400, "دادهٔ درخواست معتبر نیست.") from exc
            if not isinstance(body, dict):
                raise RequestError(400, "دادهٔ درخواست معتبر نیست.")
            return body

        def _handle(self, action: Callable[[], None]) -> None:
            try:
                self._check_origin()
                action()
            except RequestError as exc:
                self._json(
                    exc.status, {"error": {"code": exc.status, "message": str(exc)}}
                )
            except DemoError as exc:
                self._json(404, {"error": {"code": exc.code, "message": str(exc)}})
            except (OSError, TimeoutError):
                self.close_connection = True

        def do_GET(self) -> None:
            self._handle(self._get)

        def _get(self) -> None:
            path = urlsplit(self.path).path
            if path == "/api/models":
                self._json(200, service.models())
            elif path == "/api/documents":
                self._json(200, service.documents())
            elif path.startswith("/api/jobs/"):
                self._json(200, jobs.get(path.removeprefix("/api/jobs/")))
            elif path.startswith("/api/documents/") and path.endswith("/pdf"):
                key = path.removeprefix("/api/documents/").removesuffix("/pdf")
                self._file(service.pdf_path(key))
            else:
                asset = (STATIC / path.lstrip("/")).resolve()
                if path == "/":
                    asset = STATIC / "index.html"
                if not asset.is_relative_to(STATIC.resolve()) or asset.suffix not in {
                    ".html",
                    ".css",
                    ".js",
                    ".svg",
                    ".woff2",
                    ".png",
                    ".webp",
                }:
                    raise RequestError(404, "صفحه پیدا نشد.")
                self._file(asset)

        def do_POST(self) -> None:
            self._handle(self._post)

        def _post(self) -> None:
            route = urlsplit(self.path)
            if route.path == "/api/documents":
                form = parse_qs(route.query)
                name = form.get("name", ["document.pdf"])[0]
                upload_model = form.get("embedding", ["lexical"])[0]
                upload = self._body("application/pdf", MAX_PDF_BYTES)
                key = jobs.start(
                    lambda progress: service.upload(
                        name, upload, upload_model, progress
                    )
                )
            elif route.path == "/api/sample":
                sample_model = self._payload().get("embedding")
                if not isinstance(sample_model, str):
                    raise RequestError(400, "مدل امبدینگ معتبر نیست.")
                if not sample.is_file():
                    raise RequestError(404, "فایل نمونه در این نصب موجود نیست.")
                key = jobs.start(
                    lambda progress: service.upload(
                        sample.name, sample.read_bytes(), sample_model, progress
                    )
                )
            elif route.path == "/api/openrouter/keys":
                secret = self._payload().get("key")
                if not isinstance(secret, str):
                    raise RequestError(400, "کلید OpenRouter معتبر نیست.")
                try:
                    service.add_openrouter_key(secret)
                except DemoError as exc:
                    raise RequestError(
                        400, "کلید OpenRouter معتبر نیست یا سقف کلیدها پر شده است."
                    ) from exc
                self._json(200, service.models())
                return
            elif route.path == "/api/ask":
                form_data = self._payload()
                question, embedding, generation = (
                    form_data.get(field)
                    for field in ("question", "embedding", "generation")
                )
                ids = form_data.get("document_ids")
                if (
                    not isinstance(question, str)
                    or not isinstance(embedding, str)
                    or not isinstance(generation, str)
                    or not isinstance(ids, list)
                    or not all(isinstance(item, str) for item in ids)
                ):
                    raise RequestError(400, "پارامترهای پرسش معتبر نیستند.")
                key = jobs.start(
                    lambda progress: service.ask(
                        question, ids, embedding, generation, progress
                    )
                )
            else:
                raise RequestError(404, "مسیر پیدا نشد.")
            self._json(202, {"job_id": key})

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local Radbarg PDF workspace.")
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Local HTTP port (default: pick a free port).",
    )
    parser.add_argument("--data-dir", type=Path, default=Path("data/local/demo"))
    args = parser.parse_args()
    load_dotenv(Path.cwd() / ".env")
    service = DemoService(args.data_dir)
    with (
        ThreadPoolExecutor(max_workers=1) as worker,
        ThreadingHTTPServer(
            ("127.0.0.1", args.port),
            make_handler(service, Jobs(worker), Path("data/m1/en-library.pdf")),
        ) as server,
    ):
        print(f"Radbarg demo: http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
