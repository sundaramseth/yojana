"""HTTP client for the separate isolated Playwright Cloud Browser Worker service.

Also implements the Phase 4 `BrowserAdapter` protocol so `BrowserAutomationAgent`
can seamlessly launch real cloud browser sessions when `BROWSER_WORKER_URL` is set.
"""

from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

from .. import config


class WorkerClientError(Exception):
    def __init__(self, message: str, status_code: int = 502, code: str = "WORKER_UNAVAILABLE"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


class BrowserWorkerClient:
    """Client calling the private browser-worker FastAPI service over X-Worker-Secret."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        secret: Optional[str] = None,
        timeout: Optional[float] = None,
        transport: Optional[Callable[..., Tuple[int, Any]]] = None,
    ):
        self._base_url_override = base_url
        self._secret_override = secret
        self._timeout = timeout or config.BROWSER_WORKER_TIMEOUT_SECONDS
        self._transport = transport  # injectable for tests

    @property
    def base_url(self) -> str:
        return (self._base_url_override if self._base_url_override is not None else config.BROWSER_WORKER_URL).rstrip("/")

    @property
    def secret(self) -> str:
        return self._secret_override if self._secret_override is not None else config.BROWSER_WORKER_SECRET

    def is_configured(self) -> bool:
        return bool(self._transport is not None or (self.base_url and self.secret))

    def _headers(self) -> Dict[str, str]:
        return {"X-Worker-Secret": self.secret, "Content-Type": "application/json"}

    def _request_json(self, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not self.is_configured():
            raise WorkerClientError("Cloud browser worker is not configured.", status_code=503, code="WORKER_NOT_CONFIGURED")
        if self._transport is not None:
            status_code, data = self._transport(method, path, body)
        else:
            try:
                with httpx.Client(timeout=self._timeout) as client:
                    r = client.request(method, f"{self.base_url}{path}", headers=self._headers(), json=body)
                    status_code = r.status_code
                    data = r.json() if r.content else {}
            except httpx.HTTPError as exc:
                raise WorkerClientError(
                    f"Cloud browser worker unreachable: {type(exc).__name__}",
                    status_code=503,
                    code="WORKER_UNREACHABLE",
                )
        if status_code >= 400:
            err_msg = (
                (data.get("error") or {}).get("message")
                if isinstance(data, dict)
                else None
            ) or (data.get("detail") if isinstance(data, dict) else None) or "Browser worker error."
            err_code = ((data.get("error") or {}).get("code") if isinstance(data, dict) else None) or "WORKER_ERROR"
            raise WorkerClientError(str(err_msg), status_code=status_code, code=str(err_code))
        return data if isinstance(data, dict) else {}

    def _request_bytes(self, method: str, path: str) -> bytes:
        if not self.is_configured():
            raise WorkerClientError("Cloud browser worker is not configured.", status_code=503, code="WORKER_NOT_CONFIGURED")
        if self._transport is not None:
            status_code, data = self._transport(method, path, None)
            if status_code >= 400:
                raise WorkerClientError("Failed to fetch screenshot.", status_code=status_code, code="SCREENSHOT_FAILED")
            return data if isinstance(data, bytes) else bytes(data)
        try:
            with httpx.Client(timeout=self._timeout) as client:
                r = client.request(method, f"{self.base_url}{path}", headers={"X-Worker-Secret": self.secret})
                if r.status_code >= 400:
                    raise WorkerClientError("Screenshot unavailable.", status_code=r.status_code, code="SCREENSHOT_FAILED")
                return r.content
        except httpx.HTTPError as exc:
            raise WorkerClientError(f"Cloud browser worker unreachable: {type(exc).__name__}", status_code=503, code="WORKER_UNREACHABLE")

    # ---- Phase 4 BrowserAdapter protocol ----
    def create_session(self, *, session_id: str, target_url: str, tracking_code: str) -> Dict[str, Any]:
        return self.start_session(
            owner_ref=tracking_code,
            initial_url=target_url,
            ttl_seconds=config.BROWSER_SESSION_TTL_SECONDS,
            session_id=session_id,
        )

    # ---- Worker API wrappers ----
    def health(self) -> Dict[str, Any]:
        return self._request_json("GET", "/health")

    def start_session(
        self,
        *,
        owner_ref: str,
        initial_url: Optional[str] = None,
        ttl_seconds: Optional[int] = None,
        session_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"owner_ref": owner_ref}
        if initial_url:
            payload["initial_url"] = initial_url
        if ttl_seconds:
            payload["ttl_seconds"] = ttl_seconds
        if session_id:
            payload["session_id"] = session_id
        return self._request_json("POST", "/sessions", payload)

    def get_status(self, session_id: str) -> Dict[str, Any]:
        return self._request_json("GET", f"/sessions/{session_id}")

    def navigate(self, session_id: str, url: str) -> Dict[str, Any]:
        return self._request_json("POST", f"/sessions/{session_id}/navigate", {"url": url})

    def inspect(self, session_id: str) -> Dict[str, Any]:
        return self._request_json("GET", f"/sessions/{session_id}/inspect")

    def screenshot(self, session_id: str) -> bytes:
        return self._request_bytes("GET", f"/sessions/{session_id}/screenshot")

    def fill_safe(self, session_id: str, fields: List[Dict[str, str]]) -> Dict[str, Any]:
        return self._request_json("POST", f"/sessions/{session_id}/fill-safe", {"fields": fields})

    def autofill(self, session_id: str, fields: List[Dict[str, Any]]) -> Dict[str, Any]:
        return self._request_json("POST", f"/sessions/{session_id}/autofill", {"fields": fields})

    def upload_file(self, session_id: str, *, selector: str, filename: str, content_base64: str) -> Dict[str, Any]:
        return self._request_json(
            "POST",
            f"/sessions/{session_id}/upload-file",
            {"selector": selector, "filename": filename, "content_base64": content_base64},
        )

    def step(self, session_id: str, *, direction: str = "next", selector: Optional[str] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"direction": direction}
        if selector:
            payload["selector"] = selector
        return self._request_json("POST", f"/sessions/{session_id}/step", payload)

    def submit_user_input(
        self,
        session_id: str,
        *,
        selector: str,
        value: str,
        input_kind: str = "MANUAL_CORRECTION",
    ) -> Dict[str, Any]:
        return self._request_json(
            "POST",
            f"/sessions/{session_id}/user-input",
            {"selector": selector, "value": value, "input_kind": input_kind},
        )

    def click(
        self,
        session_id: str,
        *,
        selector: str,
        explicit_user_approval: bool = False,
    ) -> Dict[str, Any]:
        return self._request_json(
            "POST",
            f"/sessions/{session_id}/click",
            {"selector": selector, "explicit_user_approval": explicit_user_approval},
        )

    def close_session(self, session_id: str) -> Dict[str, Any]:
        return self._request_json("DELETE", f"/sessions/{session_id}")


browser_worker_client = BrowserWorkerClient()
