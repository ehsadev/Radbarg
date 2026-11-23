"""Exercise the local demo's browser-facing contract without external services."""

import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from socket import socket
from socketserver import BaseServer
from time import monotonic, sleep
from types import SimpleNamespace
from typing import Any, cast

from pytest import MonkeyPatch

from demo import DemoService
from demo.server import Jobs, make_handler

SAMPLE = Path(__file__).resolve().parents[1] / "data" / "m1" / "en-library.pdf"


class MemoryConnection:
    """Socket-shaped byte streams for exercising HTTP parsing without network access."""

    def __init__(self, incoming: bytes) -> None:
        self.incoming = incoming
        self.outgoing = BytesIO()

    def settimeout(self, seconds: float) -> None:
        pass

    def makefile(self, mode: str, buffering: int) -> BytesIO:
        return BytesIO(self.incoming)

    def sendall(self, data: bytes) -> None:
        self.outgoing.write(data)


def test_browser_contract(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    monkeypatch.delenv("RADBARG_LLM_MODEL", raising=False)
    monkeypatch.delenv("RADBARG_DEMO_GENERATION_MODELS", raising=False)
    with ThreadPoolExecutor(max_workers=1) as worker:
        handler = make_handler(DemoService(tmp_path), Jobs(worker), SAMPLE)

        def request(
            path: str, body: bytes | None = None, headers: dict[str, str] | None = None
        ) -> tuple[int, bytes]:
            method = "GET" if body is None else "POST"
            fields = {"Host": "127.0.0.1:8765", "Content-Length": str(len(body or b""))}
            fields.update(headers or {})
            header_lines = "".join(
                f"{key}: {value}\r\n" for key, value in fields.items()
            )
            message = f"{method} {path} HTTP/1.0\r\n{header_lines}\r\n".encode()
            connection = MemoryConnection(message + (body or b""))
            handler(
                cast(socket, connection),
                ("127.0.0.1", 12345),
                cast(BaseServer, SimpleNamespace(server_port=8765)),
            )
            response, payload = connection.outgoing.getvalue().split(b"\r\n\r\n", 1)
            return int(response.split(b" ", 2)[1]), payload

        def finish(path: str, body: bytes, content_type: str) -> dict[str, Any]:
            status, payload = request(path, body, {"Content-Type": content_type})
            assert status == 202, payload
            job_path = f"/api/jobs/{json.loads(payload)['job_id']}"
            deadline = monotonic() + 5
            while monotonic() < deadline:
                status, payload = request(job_path)
                assert status == 200
                job: dict[str, Any] = json.loads(payload)
                if job["status"] != "running":
                    assert job["status"] == "done", job
                    return job
                sleep(0.02)
            raise AssertionError("job did not finish")

        assert request("/api/models")[0] == 200
        assert request("/api/documents", headers={"Host": "elsewhere.test"})[0] == 403
        assert (
            request(
                "/api/ask",
                b"{}",
                {
                    "Content-Type": "application/json",
                    "Origin": "https://elsewhere.test",
                },
            )[0]
            == 403
        )
        assert request("/api/ask", b"{}", {"Content-Type": "text/plain"})[0] == 415
        upload = finish(
            "/api/documents?name=en-library.pdf&embedding=lexical",
            SAMPLE.read_bytes(),
            "application/pdf",
        )
        assert {"extract", "chunk", "embed", "index"} <= set(upload["stages"])
        doc_id = upload["result"]["id"]
        answer = finish(
            "/api/ask",
            json.dumps(
                {
                    "question": "How many books can a library member borrow?",
                    "document_ids": [doc_id],
                    "embedding": "lexical",
                    "generation": "extractive",
                }
            ).encode(),
            "application/json",
        )
        assert {"retrieve", "generate"} <= set(answer["stages"])
        assert "six books" in answer["result"]["answer"]
        source = answer["result"]["citations"][0]
        assert (source["document_id"], source["page_number"]) == (doc_id, 1)
        assert request(f"/api/documents/{doc_id}/pdf") == (200, SAMPLE.read_bytes())

    assert DemoService(tmp_path).documents()[0]["id"] == doc_id
