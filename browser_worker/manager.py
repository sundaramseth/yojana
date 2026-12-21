"""Thread-safe Playwright Chromium lifecycle and isolated session manager.

Architecture:
- Uses a single dedicated worker thread so Playwright's sync API is strictly serialized
  with zero cross-thread greenlet errors or race conditions.
- One isolated BrowserContext per user/application session (no shared cookies, cache,
  localStorage, or sessionStorage).
- Zero stealth plugins, zero anti-bot evasion, zero exposed remote debugging ports.
- Automatic crash detection/relaunch and background idle/TTL reaper cleanup.
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from playwright.sync_api import Browser, BrowserContext, Error as PlaywrightError, Page, Playwright, sync_playwright

from . import config
from .form_engine import (
    ENHANCED_INSPECT_JS,
    detect_fallback_required,
    fill_date_field,
    fill_text_field,
    select_dropdown,
    select_radio,
    set_checkbox,
    upload_document_file,
)
from .security import is_security_field, is_submit_control, mask_sensitive_value, validate_navigation_url

logger = logging.getLogger("yojana.browser_worker")


class WorkerError(Exception):
    def __init__(self, message: str, status_code: int = 400, code: str = "WORKER_ERROR"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


@dataclass
class SessionRecord:
    session_id: str
    owner_ref: str  # opaque hash/tracking code — never raw phone/Aadhaar
    created_at: float
    expires_at: float
    last_activity_at: float
    context: Optional[BrowserContext] = None
    page: Optional[Page] = None
    status: str = "ACTIVE"  # ACTIVE | PAUSED_FOR_OTP | PAUSED_FOR_CAPTCHA | AWAITING_USER_ACTION | CLOSED | EXPIRED | ERROR
    pending_action: Optional[str] = None
    current_url: str = ""
    last_title: str = ""
    last_error: Optional[str] = None
    closed_at: Optional[float] = None
    action_count: int = 0
    history: List[str] = field(default_factory=list)


_INSPECT_JS = """
() => {
  const getLabel = (el) => {
    if (el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl && lbl.innerText.trim()) return lbl.innerText.trim();
    }
    const parentLbl = el.closest('label');
    if (parentLbl && parentLbl.innerText.trim()) return parentLbl.innerText.trim();
    if (el.getAttribute('aria-label')) return el.getAttribute('aria-label').trim();
    if (el.getAttribute('placeholder')) return el.getAttribute('placeholder').trim();
    if (el.innerText && el.tagName.toLowerCase() === 'button') return el.innerText.trim();
    if (el.value && (el.type === 'submit' || el.type === 'button')) return String(el.value).trim();
    return el.name || el.id || '';
  };

  const els = Array.from(document.querySelectorAll('input, select, textarea, button')).slice(0, 80);
  const fields = els.map((el, idx) => {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || (tag === 'button' ? 'button' : 'text')).toLowerCase();
    if (type === 'hidden') return null;
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return null;

    const id = el.id || '';
    const name = el.getAttribute('name') || '';
    const selector = id
      ? `#${CSS.escape(id)}`
      : name
        ? `${tag}[name="${CSS.escape(name)}"]`
        : `[data-ys-idx="${idx}"]`;
    if (!id && !name) {
      el.setAttribute('data-ys-idx', String(idx));
    }

    const opts = tag === 'select'
      ? Array.from(el.options).slice(0, 60).map(o => ({ value: o.value, text: (o.text || '').trim() }))
      : [];

    const val = (tag === 'button' || type === 'submit' || type === 'button') ? '' : (el.value || '');
    return {
      field_id: id || name || `${tag}_${idx}`,
      selector,
      tag,
      input_type: type,
      name,
      label: getLabel(el).slice(0, 120),
      placeholder: (el.getAttribute('placeholder') || '').slice(0, 80),
      required: Boolean(el.required),
      disabled: Boolean(el.disabled),
      value: String(val).slice(0, 200),
      options: opts,
    };
  }).filter(Boolean);

  const bodyText = (document.body && document.body.innerText ? document.body.innerText : '')
    .replace(/\\s+/g, ' ')
    .trim()
    .slice(0, 1200);

  return {
    url: location.href,
    title: document.title || '',
    visible_text_preview: bodyText,
    fields,
  };
}
"""


class BrowserManager:
    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pw-worker")
        self._pw: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._sessions: Dict[str, SessionRecord] = {}
        self._lock = threading.Lock()
        self._stop_reaper = threading.Event()
        self._reaper_thread: Optional[threading.Thread] = None
        self._started = False
        self._launch_count = 0
        self._crash_recoveries = 0

    def start(self) -> None:
        if self._started:
            return
        if self._executor is None or getattr(self._executor, "_shutdown", False):
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pw-worker")
        self._started = True
        self._stop_reaper.clear()
        self._reaper_thread = threading.Thread(target=self._reaper_loop, daemon=True, name="pw-reaper")
        self._reaper_thread.start()

    def shutdown(self) -> None:
        self._stop_reaper.set()
        if self._reaper_thread and self._reaper_thread.is_alive():
            self._reaper_thread.join(timeout=3)
        if self._executor is not None and not getattr(self._executor, "_shutdown", False):
            try:
                self._run(self._shutdown_sync)
            except Exception as exc:
                logger.warning("Worker shutdown warning: %s", type(exc).__name__)
            self._executor.shutdown(wait=False)
        self._started = False

    def _run(self, fn, *args, **kwargs):
        if self._executor is None or getattr(self._executor, "_shutdown", False):
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pw-worker")
        return self._executor.submit(fn, *args, **kwargs).result(timeout=35)

    def _reaper_loop(self) -> None:
        while not self._stop_reaper.wait(config.REAPER_INTERVAL_SECONDS):
            try:
                self._run(self._reap_expired_sync)
            except Exception as exc:
                logger.warning("Reaper error: %s", type(exc).__name__)

    def _launch_browser_sync(self) -> Browser:
        if self._pw is None:
            self._pw = sync_playwright().start()
        launch_args = [
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-sync",
            "--no-first-run",
        ]
        kwargs: Dict[str, Any] = {
            "headless": True,
            "args": launch_args,
        }
        if config.CHROMIUM_EXECUTABLE_PATH:
            kwargs["executable_path"] = config.CHROMIUM_EXECUTABLE_PATH
        self._browser = self._pw.chromium.launch(**kwargs)
        self._launch_count += 1
        logger.info("Chromium launched (count=%s)", self._launch_count)
        return self._browser

    def _ensure_browser_sync(self) -> Browser:
        if self._browser is not None:
            try:
                if self._browser.is_connected():
                    return self._browser
            except Exception:
                pass
            # Browser disconnected / crashed — mark existing contexts errored & relaunch
            self._crash_recoveries += 1
            logger.warning("Chromium crash/disconnect detected; recovering (recovery=%s)", self._crash_recoveries)
            now = time.time()
            with self._lock:
                for s in self._sessions.values():
                    if s.status not in ("CLOSED", "EXPIRED", "ERROR"):
                        s.status = "ERROR"
                        s.last_error = "Browser process disconnected unexpectedly. Please start a new session."
                        s.context = None
                        s.page = None
                        s.closed_at = now
            self._teardown_browser_sync()
        return self._launch_browser_sync()

    def _teardown_browser_sync(self) -> None:
        if self._browser is not None:
            try:
                self._browser.close()
            except Exception:
                pass
            self._browser = None
        if self._pw is not None:
            try:
                self._pw.stop()
            except Exception:
                pass
            self._pw = None

    def _shutdown_sync(self) -> None:
        with self._lock:
            sids = list(self._sessions.keys())
        for sid in sids:
            self._close_session_sync(sid, final_status="CLOSED")
        self._teardown_browser_sync()

    def _active_count(self) -> int:
        with self._lock:
            return sum(1 for s in self._sessions.values() if s.status not in ("CLOSED", "EXPIRED", "ERROR"))

    def _reap_expired_sync(self) -> int:
        now = time.time()
        to_expire: List[str] = []
        with self._lock:
            for sid, s in self._sessions.items():
                if s.status in ("CLOSED", "EXPIRED", "ERROR"):
                    continue
                if now >= s.expires_at or (now - s.last_activity_at) >= config.IDLE_TIMEOUT_SECONDS:
                    to_expire.append(sid)
        for sid in to_expire:
            self._close_session_sync(sid, final_status="EXPIRED")
        return len(to_expire)

    def _get_live_session(self, session_id: str) -> SessionRecord:
        self._reap_expired_sync()
        with self._lock:
            s = self._sessions.get(session_id)
        if not s:
            raise WorkerError("Browser session not found.", status_code=404, code="SESSION_NOT_FOUND")
        if s.status == "EXPIRED":
            raise WorkerError("Browser session expired due to TTL or inactivity.", status_code=410, code="SESSION_EXPIRED")
        if s.status == "CLOSED":
            raise WorkerError("Browser session is closed.", status_code=410, code="SESSION_CLOSED")
        if s.status == "ERROR" or s.page is None or s.context is None:
            raise WorkerError(s.last_error or "Browser session encountered an error.", status_code=409, code="SESSION_ERROR")
        try:
            if s.page.is_closed():
                s.status = "ERROR"
                s.last_error = "Browser page closed unexpectedly."
                raise WorkerError(s.last_error, status_code=409, code="SESSION_ERROR")
        except PlaywrightError:
            s.status = "ERROR"
            s.last_error = "Browser context crashed."
            raise WorkerError(s.last_error, status_code=409, code="SESSION_ERROR")
        return s

    def _install_route_guard(self, context: BrowserContext) -> None:
        def _route_handler(route):
            req = route.request
            req_url = req.url
            if req_url in ("about:blank",) or req_url.startswith("about:"):
                route.continue_()
                return
            # Subresources (css/img/font) on data: URIs (like inline captcha SVG/PNG) are allowed;
            # main-frame navigations to data:/file:/javascript: are strictly blocked.
            if req_url.startswith("data:") and not req.is_navigation_request():
                route.continue_()
                return
            allowed, reason = validate_navigation_url(req_url)
            if not allowed:
                logger.warning("Blocked request by navigation policy: %s", reason)
                route.abort("blockedbyclient")
                return
            route.continue_()

        context.route("**/*", _route_handler)

    def _inspect_page_sync(self, s: SessionRecord) -> Dict[str, Any]:
        assert s.page is not None
        raw = s.page.evaluate(ENHANCED_INSPECT_JS)
        fields_out: List[Dict[str, Any]] = []
        has_otp = False
        has_captcha = False
        has_password = False
        has_submit = False

        fallback_reason = detect_fallback_required(raw.get("title", ""), raw.get("visible_text_preview", ""))

        for f in raw.get("fields", []):
            fid = f.get("field_id", "")
            name = f.get("name", "")
            label = f.get("label", "")
            itype = f.get("input_type", "text")
            tag = f.get("tag", "input")
            ctrl = f.get("control_type", itype)
            sec = is_security_field(fid, name, label, itype)
            sub = is_submit_control(fid, name, label, itype, tag)
            blob = f"{fid} {name} {label}".lower()

            if "otp" in blob or "ओटीपी" in blob:
                has_otp = True
            if "captcha" in blob or "कैप्चा" in blob or "सुरक्षा कोड" in blob:
                has_captcha = True
            if itype == "password" or "password" in blob or "पासवर्ड" in blob:
                has_password = True
            if sub:
                has_submit = True

            fields_out.append({
                "field_id": fid,
                "selector": f.get("selector", ""),
                "tag": tag,
                "input_type": itype,
                "control_type": ctrl,
                "name": name,
                "label": label,
                "placeholder": f.get("placeholder", ""),
                "required": bool(f.get("required")),
                "disabled": bool(f.get("disabled")),
                "value_masked": mask_sensitive_value(f.get("value", ""), fid, label, itype),
                "has_value": bool(f.get("value")),
                "checked": bool(f.get("checked", False)),
                "file_names": f.get("file_names", []),
                "accept": f.get("accept", ""),
                "validation_message": f.get("validation_message", ""),
                "is_invalid": bool(f.get("is_invalid", False)),
                "is_security_field": sec,
                "is_submit_control": sub,
                "options": f.get("options", []),
            })

        pending_action: Optional[str] = None
        new_status = "ACTIVE"
        if fallback_reason:
            pending_action = "MANUAL_FALLBACK"
            new_status = "AWAITING_USER_ACTION"
        elif has_otp:
            pending_action = "OTP"
            new_status = "PAUSED_FOR_OTP"
        elif has_captcha:
            pending_action = "CAPTCHA"
            new_status = "PAUSED_FOR_CAPTCHA"
        elif has_password:
            pending_action = "LOGIN"
            new_status = "AWAITING_USER_ACTION"
        elif has_submit:
            pending_action = "FINAL_SUBMIT_REVIEW"
            new_status = "AWAITING_USER_ACTION"

        s.current_url = raw.get("url", "")
        s.last_title = raw.get("title", "")
        s.pending_action = pending_action
        s.status = new_status
        s.last_activity_at = time.time()

        return {
            "session_id": s.session_id,
            "status": s.status,
            "url": s.current_url,
            "title": s.last_title,
            "pending_action": pending_action,
            "fallback_required": bool(fallback_reason),
            "fallback_reason": fallback_reason,
            "visible_text_preview": raw.get("visible_text_preview", ""),
            "fields": fields_out,
            "validation_messages": raw.get("validation_messages", []),
            "step_info": raw.get("step_info", {}),
            "requires_user_action": {
                "otp": has_otp,
                "captcha": has_captcha,
                "login": has_password,
                "final_submit": has_submit,
            },
            "expires_in_seconds": max(0, int(s.expires_at - time.time())),
        }

    def _serialize_status(self, s: SessionRecord) -> Dict[str, Any]:
        return {
            "session_id": s.session_id,
            "owner_ref": s.owner_ref,
            "status": s.status,
            "current_url": s.current_url,
            "title": s.last_title,
            "pending_action": s.pending_action,
            "last_error": s.last_error,
            "action_count": s.action_count,
            "created_at": s.created_at,
            "expires_at": s.expires_at,
            "expires_in_seconds": max(0, int(s.expires_at - time.time())) if s.status not in ("CLOSED", "EXPIRED", "ERROR") else 0,
            "last_activity_at": s.last_activity_at,
        }

    def _close_session_sync(self, session_id: str, final_status: str = "CLOSED") -> Optional[Dict[str, Any]]:
        with self._lock:
            s = self._sessions.get(session_id)
        if not s:
            return None
        if s.context is not None:
            try:
                s.context.close()
            except Exception:
                pass
        s.context = None
        s.page = None
        if s.status not in ("CLOSED", "EXPIRED", "ERROR"):
            s.status = final_status
        s.closed_at = s.closed_at or time.time()
        s.pending_action = None
        return self._serialize_status(s)

    # ================= PUBLIC THREAD-SAFE OPERATIONS =================

    def health(self) -> Dict[str, Any]:
        def _check():
            self._reap_expired_sync()
            connected = False
            if self._browser is not None:
                try:
                    connected = self._browser.is_connected()
                except Exception:
                    connected = False
            return {
                "ok": True,
                "browser_connected": connected,
                "active_sessions": self._active_count(),
                "max_sessions": config.MAX_CONCURRENT_SESSIONS,
                "session_ttl_seconds": config.SESSION_TTL_SECONDS,
                "idle_timeout_seconds": config.IDLE_TIMEOUT_SECONDS,
                "launch_count": self._launch_count,
                "crash_recoveries": self._crash_recoveries,
                "test_hosts_enabled": bool(config.ALLOW_TEST_HOSTS),
                "pid": os.getpid(),
            }

        return self._run(_check)

    def create_session(
        self,
        *,
        owner_ref: str,
        initial_url: Optional[str] = None,
        ttl_seconds: Optional[int] = None,
        session_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if initial_url:
            allowed, reason = validate_navigation_url(initial_url)
            if not allowed:
                raise WorkerError(reason, status_code=403, code="NAVIGATION_BLOCKED")

        def _create():
            self._reap_expired_sync()
            if self._active_count() >= config.MAX_CONCURRENT_SESSIONS:
                raise WorkerError(
                    f"Worker at capacity ({config.MAX_CONCURRENT_SESSIONS} active sessions). Please retry shortly.",
                    status_code=429,
                    code="CAPACITY_REACHED",
                )

            browser = self._ensure_browser_sync()
            sid = session_id or f"bsess-{uuid.uuid4().hex[:16]}"
            now = time.time()
            ttl = max(5, min(config.SESSION_TTL_SECONDS, int(ttl_seconds))) if ttl_seconds else config.SESSION_TTL_SECONDS

            # Brand-new isolated BrowserContext (zero shared cookies, storage, cache)
            context = browser.new_context(
                viewport={"width": config.VIEWPORT_WIDTH, "height": config.VIEWPORT_HEIGHT},
                accept_downloads=False,
                java_script_enabled=True,
                ignore_https_errors=False,
            )
            context.set_default_navigation_timeout(config.NAV_TIMEOUT_MS)
            context.set_default_timeout(config.ACTION_TIMEOUT_MS)
            self._install_route_guard(context)
            page = context.new_page()

            rec = SessionRecord(
                session_id=sid,
                owner_ref=owner_ref[:64],
                created_at=now,
                expires_at=now + ttl,
                last_activity_at=now,
                context=context,
                page=page,
                status="ACTIVE",
            )
            with self._lock:
                self._sessions[sid] = rec

            if initial_url:
                try:
                    page.goto(initial_url, wait_until="domcontentloaded", timeout=config.NAV_TIMEOUT_MS)
                    rec.history.append(initial_url)
                    rec.action_count += 1
                    snap = self._inspect_page_sync(rec)
                    return {**self._serialize_status(rec), "snapshot": snap}
                except PlaywrightError as exc:
                    self._close_session_sync(sid, final_status="ERROR")
                    rec.last_error = f"Navigation failed: {str(exc)[:180]}"
                    raise WorkerError(rec.last_error, status_code=502, code="NAVIGATION_FAILED")

            return self._serialize_status(rec)

        return self._run(_create)

    def get_status(self, session_id: str) -> Dict[str, Any]:
        def _get():
            self._reap_expired_sync()
            with self._lock:
                s = self._sessions.get(session_id)
            if not s:
                raise WorkerError("Browser session not found.", status_code=404, code="SESSION_NOT_FOUND")
            return self._serialize_status(s)

        return self._run(_get)

    def navigate(self, session_id: str, url: str) -> Dict[str, Any]:
        allowed, reason = validate_navigation_url(url)
        if not allowed:
            raise WorkerError(reason, status_code=403, code="NAVIGATION_BLOCKED")

        def _nav():
            s = self._get_live_session(session_id)
            assert s.page is not None
            try:
                s.page.goto(url, wait_until="domcontentloaded", timeout=config.NAV_TIMEOUT_MS)
                s.action_count += 1
                s.history.append(url)
                return self._inspect_page_sync(s)
            except PlaywrightError as exc:
                msg = str(exc)[:180]
                if "ERR_BLOCKED_BY_CLIENT" in msg:
                    raise WorkerError("Navigation blocked by domain/SSRF policy.", status_code=403, code="NAVIGATION_BLOCKED")
                raise WorkerError(f"Navigation failed: {msg}", status_code=502, code="NAVIGATION_FAILED")

        return self._run(_nav)

    def inspect(self, session_id: str) -> Dict[str, Any]:
        def _insp():
            s = self._get_live_session(session_id)
            return self._inspect_page_sync(s)

        return self._run(_insp)

    def screenshot(self, session_id: str) -> bytes:
        def _shot():
            s = self._get_live_session(session_id)
            assert s.page is not None
            s.last_activity_at = time.time()
            try:
                return s.page.screenshot(type="png", full_page=False, timeout=config.ACTION_TIMEOUT_MS)
            except PlaywrightError as exc:
                raise WorkerError(f"Screenshot failed: {str(exc)[:160]}", status_code=500, code="SCREENSHOT_FAILED")

        return self._run(_shot)

    def fill_safe_fields(self, session_id: str, fields: List[Dict[str, str]]) -> Dict[str, Any]:
        """Fill ONLY non-security fields (refuses OTP, CAPTCHA, password, submit controls)."""
        def _fill():
            s = self._get_live_session(session_id)
            assert s.page is not None
            filled: List[str] = []
            skipped_security: List[str] = []
            errors: List[str] = []

            snap = self._inspect_page_sync(s)
            by_selector = {f["selector"]: f for f in snap["fields"]}
            by_id = {f["field_id"]: f for f in snap["fields"]}

            for item in fields[:50]:
                target_sel = (item.get("selector") or "").strip()
                target_id = (item.get("field_id") or "").strip()
                val = str(item.get("value") or "")
                meta = by_selector.get(target_sel) or by_id.get(target_id)
                if not meta:
                    errors.append(f"Field not found: {target_id or target_sel}")
                    continue
                if meta["is_security_field"] or meta["is_submit_control"]:
                    skipped_security.append(meta["field_id"])
                    continue
                sel = meta["selector"]
                try:
                    if meta["tag"] == "select":
                        s.page.select_option(sel, val, timeout=config.ACTION_TIMEOUT_MS)
                    else:
                        s.page.fill(sel, val, timeout=config.ACTION_TIMEOUT_MS)
                    filled.append(meta["field_id"])
                    s.action_count += 1
                except PlaywrightError:
                    errors.append(f"Failed to fill: {meta['field_id']}")

            new_snap = self._inspect_page_sync(s)
            return {
                "filled": filled,
                "skipped_security_fields": skipped_security,
                "errors": errors,
                "snapshot": new_snap,
            }

        return self._run(_fill)

    def submit_user_input(
        self,
        session_id: str,
        *,
        selector: str,
        value: str,
        input_kind: str = "MANUAL_CORRECTION",
    ) -> Dict[str, Any]:
        """Enter explicit user-supplied input (OTP, CAPTCHA answer, manual correction).

        NEVER logs or echoes back `value`.
        """
        def _enter():
            s = self._get_live_session(session_id)
            assert s.page is not None
            try:
                loc = s.page.locator(selector).first
                tag = loc.evaluate("el => el.tagName.toLowerCase()", timeout=config.ACTION_TIMEOUT_MS)
                if tag == "select":
                    loc.select_option(value, timeout=config.ACTION_TIMEOUT_MS)
                else:
                    loc.fill(value, timeout=config.ACTION_TIMEOUT_MS)
                s.action_count += 1
                s.last_activity_at = time.time()
                return {
                    "ok": True,
                    "input_kind": input_kind,
                    "snapshot": self._inspect_page_sync(s),
                }
            except PlaywrightError:
                raise WorkerError("Could not apply user input to the specified element.", status_code=400, code="INPUT_FAILED")

        return self._run(_enter)

    def click_element(
        self,
        session_id: str,
        *,
        selector: str,
        explicit_user_approval: bool = False,
    ) -> Dict[str, Any]:
        def _click():
            s = self._get_live_session(session_id)
            assert s.page is not None
            snap = self._inspect_page_sync(s)
            meta = next((f for f in snap["fields"] if f["selector"] == selector or f["field_id"] == selector), None)
            actual_sel = meta["selector"] if meta else selector
            if meta and meta["is_submit_control"] and not explicit_user_approval:
                raise WorkerError(
                    "Explicit user approval is required before clicking submit/final buttons.",
                    status_code=400,
                    code="APPROVAL_REQUIRED",
                )
            try:
                s.page.locator(actual_sel).first.click(timeout=config.ACTION_TIMEOUT_MS)
                try:
                    s.page.wait_for_load_state("domcontentloaded", timeout=min(5000, config.NAV_TIMEOUT_MS))
                except PlaywrightError:
                    pass
                s.action_count += 1
                s.last_activity_at = time.time()
                return {"ok": True, "snapshot": self._inspect_page_sync(s)}
            except PlaywrightError as exc:
                raise WorkerError(f"Click action failed: {str(exc)[:140]}", status_code=400, code="CLICK_FAILED")

        return self._run(_click)

    def autofill_typed_fields(self, session_id: str, fields: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Fill typed controls (text/textarea/select/radio/checkbox/date) and verify every field after filling."""
        def _auto():
            s = self._get_live_session(session_id)
            assert s.page is not None
            snap = self._inspect_page_sync(s)
            if snap.get("fallback_required"):
                return {
                    "fallback_required": True,
                    "fallback_reason": snap.get("fallback_reason"),
                    "results": [],
                    "snapshot": snap,
                }

            by_sel = {f["selector"]: f for f in snap["fields"]}
            by_id = {f["field_id"]: f for f in snap["fields"]}
            results: List[Dict[str, Any]] = []

            for item in fields[:60]:
                target_sel = str(item.get("selector") or "").strip()
                target_id = str(item.get("field_id") or "").strip()
                val = item.get("value")
                meta = by_sel.get(target_sel) or by_id.get(target_id)
                if not meta:
                    results.append({
                        "field_id": target_id or target_sel,
                        "selector": target_sel,
                        "verified": False,
                        "status": "NOT_FOUND",
                        "error": "Field not found on current step.",
                    })
                    continue
                if meta["is_security_field"] or meta["is_submit_control"]:
                    results.append({
                        "field_id": meta["field_id"],
                        "selector": meta["selector"],
                        "control_type": meta.get("control_type", meta["input_type"]),
                        "verified": False,
                        "status": "SKIPPED_SECURITY",
                    })
                    continue
                ctrl = item.get("control_type") or meta.get("control_type") or meta["input_type"]
                sel = meta["selector"]
                try:
                    if ctrl == "select":
                        res = select_dropdown(s.page, sel, str(val), config.ACTION_TIMEOUT_MS)
                    elif ctrl == "radio":
                        res = select_radio(s.page, sel, str(val), config.ACTION_TIMEOUT_MS)
                    elif ctrl == "checkbox":
                        desired = val if isinstance(val, bool) else str(val).lower() in ("1", "true", "yes", "checked")
                        res = set_checkbox(s.page, sel, desired, config.ACTION_TIMEOUT_MS)
                    elif ctrl == "date":
                        res = fill_date_field(s.page, sel, str(val), config.ACTION_TIMEOUT_MS)
                    elif ctrl == "file":
                        results.append({
                            "field_id": meta["field_id"],
                            "selector": sel,
                            "control_type": "file",
                            "verified": False,
                            "status": "USE_UPLOAD_ENDPOINT",
                        })
                        continue
                    else:
                        res = fill_text_field(s.page, sel, str(val), config.ACTION_TIMEOUT_MS)
                    s.action_count += 1
                    results.append({
                        "field_id": meta["field_id"],
                        "selector": sel,
                        "control_type": ctrl,
                        **res,
                    })
                except PlaywrightError as exc:
                    results.append({
                        "field_id": meta["field_id"],
                        "selector": sel,
                        "control_type": ctrl,
                        "verified": False,
                        "status": "ERROR",
                        "error": str(exc)[:140],
                    })

            new_snap = self._inspect_page_sync(s)
            return {
                "fallback_required": new_snap.get("fallback_required", False),
                "fallback_reason": new_snap.get("fallback_reason"),
                "results": results,
                "verified_count": sum(1 for r in results if r.get("verified")),
                "failed_count": sum(1 for r in results if r.get("status") in ("ERROR", "MISMATCH", "NOT_FOUND")),
                "skipped_security_count": sum(1 for r in results if r.get("status") == "SKIPPED_SECURITY"),
                "snapshot": new_snap,
            }

        return self._run(_auto)

    def upload_file(
        self,
        session_id: str,
        *,
        selector: str,
        filename: str,
        content_base64: str,
    ) -> Dict[str, Any]:
        """Upload a validated document into a portal file input and purge temp file immediately."""
        def _up():
            s = self._get_live_session(session_id)
            assert s.page is not None
            try:
                res = upload_document_file(
                    s.page,
                    selector,
                    filename=filename,
                    content_base64=content_base64,
                    timeout_ms=config.ACTION_TIMEOUT_MS,
                )
                s.action_count += 1
                s.last_activity_at = time.time()
                return {**res, "snapshot": self._inspect_page_sync(s)}
            except PlaywrightError as exc:
                raise WorkerError(f"File upload failed: {str(exc)[:140]}", status_code=400, code="UPLOAD_FAILED")

        return self._run(_up)

    def navigate_step(self, session_id: str, direction: str = "next", selector: Optional[str] = None) -> Dict[str, Any]:
        """Navigate multi-step form (next/prev). Strictly refuses final submit buttons."""
        def _step():
            s = self._get_live_session(session_id)
            assert s.page is not None
            snap = self._inspect_page_sync(s)
            if snap.get("fallback_required"):
                raise WorkerError(snap.get("fallback_reason") or "Portal blocked automation.", status_code=403, code="FALLBACK_REQUIRED")

            target_sel = selector
            if not target_sel:
                step_info = snap.get("step_info") or {}
                candidates = step_info.get("next_buttons" if direction == "next" else "prev_buttons") or []
                if not candidates:
                    raise WorkerError(f"No '{direction}' navigation button found on this page.", status_code=404, code="STEP_BUTTON_NOT_FOUND")
                target_sel = candidates[0]["selector"]

            meta = next((f for f in snap["fields"] if f["selector"] == target_sel or f["field_id"] == target_sel), None)
            if meta and meta.get("is_submit_control"):
                raise WorkerError(
                    "Refusing to click final submit button via step navigation. Explicit user approval is required.",
                    status_code=400,
                    code="APPROVAL_REQUIRED",
                )
            try:
                s.page.locator(target_sel).first.click(timeout=config.ACTION_TIMEOUT_MS)
                try:
                    s.page.wait_for_load_state("domcontentloaded", timeout=min(5000, config.NAV_TIMEOUT_MS))
                except PlaywrightError:
                    pass
                s.action_count += 1
                s.last_activity_at = time.time()
                return {"ok": True, "direction": direction, "snapshot": self._inspect_page_sync(s)}
            except PlaywrightError as exc:
                raise WorkerError(f"Step navigation failed: {str(exc)[:140]}", status_code=400, code="STEP_FAILED")

        return self._run(_step)

    def close_session(self, session_id: str) -> Dict[str, Any]:
        res = self._run(self._close_session_sync, session_id, "CLOSED")
        if res is None:
            raise WorkerError("Browser session not found.", status_code=404, code="SESSION_NOT_FOUND")
        return res

    def simulate_browser_crash_for_test(self) -> None:
        """TEST-ONLY helper: closes underlying Chromium process to verify crash recovery."""
        if config.is_production():
            raise WorkerError("Not permitted in production.", status_code=403)

        def _crash():
            if self._browser is not None:
                self._browser.close()

        self._run(_crash)


browser_manager = BrowserManager()
