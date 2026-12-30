"""Exercise real HTTP request framing and response parsing with simulated socket waits."""
import io
import json
from http.client import IncompleteRead

import pytest

from . import responses as api


@pytest.mark.parametrize("failure", [None, "connect", "upload", "response_headers", "response_body", "count",
                                     "temporary_403"])
def test_generation_timeout_and_recovery(tmp_path, monkeypatch, failure):
    connections = []
    waits = []
    monkeypatch.setattr(api.api_retry.time, "sleep", waits.append)

    class Socket:
        def __init__(self, timeout):
            self.timeout = timeout
            self.sent = bytearray()

        def settimeout(self, seconds):
            self.timeout = seconds

        def sendall(self, data):
            assert self.timeout == 150
            if len(connections) == 2 and failure == "upload":
                raise TimeoutError
            self.sent.extend(data)

        def makefile(self, mode):
            head, body = self.sent.split(b"\r\n\r\n", 1)
            count = head.startswith(b"POST /v1/responses/input_tokens ")
            assert self.timeout == (150 if count else 900)
            delay = 151 if count and failure == "count" else 7 if count else (
                901 if failure == "response_headers" else 300)
            timeout = self.timeout

            class Stream(io.BytesIO):
                def readline(self, *args):
                    if delay > timeout:
                        raise TimeoutError
                    return super().readline(*args)

            if count:
                result = dict(input_tokens=1000)
            else:
                assert head.startswith(b"POST /v1/responses ")
                if failure == "temporary_403":
                    if len(connections) == 2:
                        return Stream(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nRetry-After: 4\r\n\r\n")
                    assert self.sent == sent[1].sent
                request = json.loads(body)
                assert request["store"] is False
                result = dict(request, id="resp_test", status="completed",
                              usage=dict(input_tokens=1000, output_tokens=50, total_tokens=1050,
                                         input_tokens_details=dict(cached_tokens=0, cache_write_tokens=0)))
            data = json.dumps(result).encode()
            headers = (f"HTTP/1.1 200 OK\r\nx-request-id: req_test\r\n"
                       f"Content-Length: {len(data)}\r\n\r\n").encode()
            if not count and failure == "response_body":
                data = data[:10]
            return Stream(headers + data)

        def close(self):
            pass

    sent = []

    def connect(conn):
        assert conn.timeout == 150
        connections.append(conn)
        if len(connections) == 2 and failure == "connect":
            raise TimeoutError
        conn.sock = Socket(conn.timeout)
        sent.append(conn.sock)

    monkeypatch.setattr(api.HTTPSConnection, "connect", connect)
    monkeypatch.setenv("OPENAI_API_KEY", "offline")
    body = dict(model="gpt-6.2-sol", reasoning=dict(effort="low"), service_tier="default",
                background=False, store=False, max_output_tokens=32768)

    def send(db):
        return api.Ledger(db, api.API(), api.USD, api.USD).send("doc", "initial", 0, body)

    interrupted = failure not in (None, "temporary_403")
    with api.workspace(tmp_path) as db:
        if interrupted:
            with pytest.raises(IncompleteRead if failure == "response_body" else TimeoutError):
                send(db)
            row = db.execute("SELECT * FROM events WHERE kind LIKE '%_error'").fetchone()
            assert json.loads(row["raw"])["phase"] == ("response_headers" if failure == "count" else failure)
            if failure == "response_body":
                assert row["http"] == 200 and row["request_id"] == "req_test"
        else:
            assert send(db)["id"] == "resp_test"
            assert api.spending(db)["receipted_nanousd"] == 2500000
    with api.workspace(tmp_path) as db:
        if interrupted:
            with pytest.raises(ValueError, match="Uncertain"):
                send(db)
        else:
            assert send(db)["id"] == "resp_test"
        pending = interrupted and failure != "count"
        assert api.spending(db)["reserved_nanousd"] == (api.reserve(1000, 32768) if pending else 0)
        if failure == "temporary_403":
            assert waits == [4] and len(connections) == 3
            assert db.execute("SELECT count(*) FROM events WHERE kind='intent'").fetchone()[0] == 1
        else:
            assert not waits and len(connections) == (1 if failure == "count" else 2)


@pytest.mark.parametrize("last", [429, TimeoutError("lost response")])
def test_repeated_pause_keeps_the_retry_limit_and_never_replays_unknown_usage(tmp_path, monkeypatch, last):
    from unittest.mock import Mock

    def response(code, data):
        reply = Mock(status=code)
        reply.getheader.return_value = None
        reply.read.return_value = json.dumps(data).encode()
        return reply

    monkeypatch.setenv("OPENAI_API_KEY", "offline")
    monkeypatch.setattr(api.api_retry.time, "sleep", lambda seconds: None)
    conn = Mock()
    conn.getresponse.side_effect = [
        response(200, {"input_tokens": 1000}), response(429, {}), response(429, {}),
        response(429, {}) if last == 429 else last,
    ]
    monkeypatch.setattr(api, "HTTPSConnection", lambda *args, **kwargs: conn)
    def send(db):
        return api.Ledger(db, api.API(), api.USD, api.USD).send(
            "doc", "initial", 0, {"model": "gpt-6.2-sol", "max_output_tokens": 1024})

    def pause():
        raise api.api_retry.RetryBoundary()

    for attempt in (1, 2):
        with api.workspace(tmp_path) as db, api.api_retry.guard(pause):
            with pytest.raises(api.api_retry.RetryBoundary):
                send(db)
            event = db.execute("SELECT raw FROM events WHERE kind='create_paused' ORDER BY seq DESC").fetchone()
            assert json.loads(event[0])["next_attempt"] == attempt
            assert not api.spending(db)["unknown"]
    with api.workspace(tmp_path) as db:
        with pytest.raises(ValueError if last == 429 else TimeoutError):
            send(db)
        assert len(api.spending(db)["unknown"]) == 1
        with pytest.raises(ValueError, match="Uncertain submission"):
            send(db)
    assert conn.request.call_count == 4
