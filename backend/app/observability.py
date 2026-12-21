"""Lightweight thread-safe in-memory observability metrics & alert checks (Phase 8).

Stores ONLY aggregate counters and timings — zero PII, zero prompts, zero secrets.
"""

import threading
import time
from typing import Any, Dict, List


class MetricsStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.started_at = time.time()
        self.total_requests = 0
        self.total_4xx = 0
        self.total_5xx = 0
        self.total_duration_ms = 0.0
        self.max_duration_ms = 0.0
        self.payment_webhook_errors = 0

    def record_request(self, status_code: int, duration_ms: float) -> None:
        with self._lock:
            self.total_requests += 1
            if 400 <= status_code < 500:
                self.total_4xx += 1
            elif status_code >= 500:
                self.total_5xx += 1
            self.total_duration_ms += duration_ms
            if duration_ms > self.max_duration_ms:
                self.max_duration_ms = duration_ms

    def record_webhook_error(self) -> None:
        with self._lock:
            self.payment_webhook_errors += 1

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            uptime_s = round(time.time() - self.started_at, 1)
            avg_ms = round(self.total_duration_ms / max(1, self.total_requests), 2)
            err_rate = round((self.total_5xx / max(1, self.total_requests)) * 100, 2)
            return {
                "uptime_seconds": uptime_s,
                "total_requests": self.total_requests,
                "total_4xx": self.total_4xx,
                "total_5xx": self.total_5xx,
                "error_rate_5xx_pct": err_rate,
                "avg_latency_ms": avg_ms,
                "max_latency_ms": round(self.max_duration_ms, 2),
                "payment_webhook_errors": self.payment_webhook_errors,
            }


metrics_store = MetricsStore()


def evaluate_alerts(
    *,
    db_ok: bool,
    metrics: Dict[str, Any],
    failed_payments: int,
    pending_refunds: int,
    open_tickets: int,
) -> List[Dict[str, str]]:
    alerts: List[Dict[str, str]] = []
    if not db_ok:
        alerts.append({"severity": "CRITICAL", "code": "DATABASE_UNAVAILABLE", "message": "Database readiness ping failed."})
    if metrics.get("error_rate_5xx_pct", 0) >= 5.0 and metrics.get("total_requests", 0) >= 20:
        alerts.append({"severity": "CRITICAL", "code": "HIGH_5XX_RATE", "message": f"5xx error rate is {metrics['error_rate_5xx_pct']}%."})
    if metrics.get("payment_webhook_errors", 0) > 0:
        alerts.append({"severity": "WARNING", "code": "PAYMENT_WEBHOOK_ERRORS", "message": f"{metrics['payment_webhook_errors']} webhook verification/processing error(s)."})
    if failed_payments >= 5:
        alerts.append({"severity": "WARNING", "code": "FAILED_PAYMENTS_SPIKE", "message": f"{failed_payments} failed payment(s) require review."})
    if pending_refunds >= 3:
        alerts.append({"severity": "INFO", "code": "PENDING_REFUNDS", "message": f"{pending_refunds} refund request(s) awaiting admin action."})
    if open_tickets >= 10:
        alerts.append({"severity": "INFO", "code": "SUPPORT_QUEUE_GROWING", "message": f"{open_tickets} open support request(s)."})
    return alerts
