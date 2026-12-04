"""Tests for observability: request ids, metrics, structured logging."""

import json
import logging

from app.core.observability import JsonLogFormatter, request_id_ctx


async def test_response_carries_a_request_id(client):
    resp = await client.get("/health")
    assert "x-request-id" in {k.lower() for k in resp.headers}


async def test_incoming_request_id_is_propagated(client):
    resp = await client.get("/health", headers={"X-Request-ID": "trace-123"})
    assert resp.headers.get("x-request-id") == "trace-123"


async def test_metrics_endpoint_exposes_prometheus_text(client):
    await client.get("/health")  # record at least one request
    resp = await client.get("/metrics")
    assert resp.status_code == 200
    assert "text/plain" in resp.headers.get("content-type", "")
    assert "http_requests_total" in resp.text


def test_json_log_line_includes_request_id():
    token = request_id_ctx.set("req-xyz")
    try:
        record = logging.LogRecord("svc", logging.INFO, "f.py", 1, "hello", None, None)
        parsed = json.loads(JsonLogFormatter().format(record))
    finally:
        request_id_ctx.reset(token)

    assert parsed["request_id"] == "req-xyz"
    assert parsed["message"] == "hello"
    assert parsed["level"] == "INFO"
