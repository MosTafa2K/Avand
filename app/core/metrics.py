from prometheus_client import Counter, Histogram

REQUESTS = Counter("avand_http_requests_total", "HTTP requests", ["method", "route", "status"])
LATENCY = Histogram(
    "avand_http_request_duration_seconds", "HTTP request duration", ["method", "route"]
)
PAYMENTS_NEEDING_REFUND = Counter(
    "avand_payments_refund_required_total", "Payments received for orders that cannot be paid"
)
