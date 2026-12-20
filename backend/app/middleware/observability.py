"""Per-request correlation id, access logging, and Prometheus metrics."""

import logging
import time
from uuid import uuid4

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.device_access import HEADER, device_access_ctx, parse_device_access
from app.core.observability import REQUEST_COUNT, REQUEST_LATENCY, request_id_ctx

logger = logging.getLogger("app.access")


def _route_path(request: Request) -> str:
    """Prefer the route template (e.g. /tasks/{id}) to keep metric cardinality low."""
    route = request.scope.get("route")
    return getattr(route, "path", None) or request.url.path


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = request.headers.get("X-Request-ID") or uuid4().hex
        token = request_id_ctx.set(request_id)
        access_token = device_access_ctx.set(parse_device_access(request.headers.get(HEADER)))
        start = time.perf_counter()
        try:
            response = await call_next(request)
            elapsed = time.perf_counter() - start
            path = _route_path(request)
            REQUEST_LATENCY.labels(request.method, path).observe(elapsed)
            REQUEST_COUNT.labels(request.method, path, str(response.status_code)).inc()
            response.headers["X-Request-ID"] = request_id
            logger.info(
                f"{request.method} {path} -> {response.status_code} ({elapsed * 1000:.1f}ms)"
            )
            return response
        except Exception:
            REQUEST_COUNT.labels(request.method, _route_path(request), "500").inc()
            logger.exception(f"{request.method} {_route_path(request)} -> error")
            raise
        finally:
            request_id_ctx.reset(token)
            device_access_ctx.reset(access_token)
