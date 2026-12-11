"""F8: Prometheus text exposition (format 0.0.4) without a dependency. Pure: no framework, no database.

* `Metric`/`render` turn named samples into the exposition text (HELP/TYPE lines, label escaping, stable order).
* `HttpRecorder` is a small thread-safe request counter + latency histogram, keyed by route TEMPLATE (never the raw path,
  so ids cannot explode the number of series) and status class. It lives in one process; with several API processes each
  exposes its own numbers and Prometheus sums them.
Nothing here ever receives a token, a password, a user name or an e-mail address.
"""

import math
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

LATENCY_BUCKETS = (0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)
Labels = Mapping[str, str]


def route_template(raw_path: str, route_path: str | None) -> str:
    """Label for a request: the matched route TEMPLATE including any mount/router prefix, never the raw path.

    Some FastAPI/Starlette versions expose only the inner router's relative path (`/pbs/{pbs_id}`) as `route.path`. The
    prefix is recovered from the raw path: it is whatever precedes the last N segments, where N is the template's segment
    count. It is trusted only if every static template segment equals the matching raw segment; otherwise the template is
    returned unchanged (we never invent a prefix). Unmatched requests are labelled "unmatched" (no raw path is recorded).
    """
    if not route_path:
        return "unmatched"
    tmpl = [x for x in route_path.split("/") if x]
    raw = [x for x in raw_path.split("/") if x]
    n = len(tmpl)
    if n == 0 or len(raw) <= n:
        return route_path
    tail = raw[-n:]
    for t, r in zip(tmpl, tail, strict=True):
        if not (t.startswith("{") and t.endswith("}")) and t != r:
            return route_path
    return "/" + "/".join([*raw[:-n], *tmpl])


@dataclass(frozen=True)
class Metric:
    name: str
    help: str
    kind: str  # "gauge" | "counter" | "histogram"
    samples: Sequence[tuple[str, Labels, float]] = field(
        default_factory=tuple
    )  # (suffix, labels, value)


def _escape_label(v: str) -> str:
    return v.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _escape_help(v: str) -> str:
    return v.replace("\\", "\\\\").replace("\n", "\\n")


def _fmt(v: float) -> str:
    if math.isnan(v):
        return "NaN"
    if math.isinf(v):
        return "+Inf" if v > 0 else "-Inf"
    return repr(int(v)) if float(v).is_integer() and abs(v) < 1e15 else repr(float(v))


def render(metrics: Sequence[Metric]) -> str:
    lines: list[str] = []
    for m in metrics:
        lines.append(f"# HELP {m.name} {_escape_help(m.help)}")
        lines.append(f"# TYPE {m.name} {m.kind}")
        for suffix, labels, value in m.samples:
            lab = ",".join(f'{k}="{_escape_label(str(v))}"' for k, v in sorted(labels.items()))
            lines.append(
                f"{m.name}{suffix}{{{lab}}} {_fmt(value)}"
                if lab
                else f"{m.name}{suffix} {_fmt(value)}"
            )
    return "\n".join(lines) + "\n"


def gauge(name: str, help_text: str, value: float, **labels: str) -> Metric:
    return Metric(name, help_text, "gauge", (("", labels, value),))


class HttpRecorder:
    def __init__(self, buckets: Sequence[float] = LATENCY_BUCKETS) -> None:
        self._buckets = tuple(sorted(buckets))
        self._lock = threading.Lock()
        self._count: dict[tuple[str, str, str], int] = {}
        self._hist: dict[tuple[str, str], tuple[list[int], float, int]] = {}

    def observe(self, method: str, route: str, status: int, seconds: float) -> None:
        klass = f"{status // 100}xx"
        with self._lock:
            self._count[(method, route, klass)] = self._count.get((method, route, klass), 0) + 1
            counts, total, n = self._hist.get((method, route), ([0] * len(self._buckets), 0.0, 0))
            counts = list(counts)
            for i, upper in enumerate(self._buckets):
                if seconds <= upper:
                    counts[i] += 1
            self._hist[(method, route)] = (counts, total + seconds, n + 1)

    def metrics(self) -> list[Metric]:
        with self._lock:
            counts = dict(self._count)
            hist = dict(self._hist)
        requests = Metric(
            "bpms_http_requests_total",
            "HTTP requests handled by this process.",
            "counter",
            tuple(
                ("", {"method": m, "route": r, "status_class": k}, float(v))
                for (m, r, k), v in sorted(counts.items())
            ),
        )
        samples: list[tuple[str, Labels, float]] = []
        for (method, route), (bucket_counts, total, n) in sorted(hist.items()):
            base = {"method": method, "route": route}
            samples += [
                ("_bucket", {**base, "le": _fmt(u)}, float(c))
                for u, c in zip(self._buckets, bucket_counts, strict=True)
            ]
            samples += [
                ("_bucket", {**base, "le": "+Inf"}, float(n)),
                ("_sum", base, total),
                ("_count", base, float(n)),
            ]
        latency = Metric(
            "bpms_http_request_duration_seconds",
            "HTTP request latency by route template.",
            "histogram",
            tuple(samples),
        )
        return [requests, latency]
