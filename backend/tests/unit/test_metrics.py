"""F8: the Prometheus text rendering and the in-process HTTP recorder (pure)."""

from app.core.metrics import HttpRecorder, Metric, gauge, render, route_template


def test_gauge_renders_help_type_and_value() -> None:
    out = render([gauge("bpms_active_models", "Active models.", 3)])
    assert (
        out
        == "# HELP bpms_active_models Active models.\n# TYPE bpms_active_models gauge\nbpms_active_models 3\n"
    )


def test_labels_are_sorted_and_escaped() -> None:
    m = Metric("x_info", "h", "gauge", (("", {"b": 'q"uote', "a": "back\\slash\nnewline"}, 1.0),))
    line = render([m]).splitlines()[2]
    assert line == 'x_info{a="back\\\\slash\\nnewline",b="q\\"uote"} 1'


def test_help_text_cannot_break_the_format() -> None:
    out = render([gauge("g", "line one\nline two \\ end", 1)])
    assert (
        out.splitlines()[0] == "# HELP g line one\\nline two \\\\ end"
        and len(out.splitlines()) == 3
    )


def test_floats_and_special_values() -> None:
    out = render(
        [
            Metric(
                "m",
                "h",
                "gauge",
                (("", {}, 1.5), ("", {"k": "a"}, float("nan")), ("", {"k": "b"}, float("inf"))),
            )
        ]
    )
    assert "m 1.5\n" in out and 'm{k="a"} NaN\n' in out and 'm{k="b"} +Inf\n' in out


def test_recorder_counts_by_template_and_status_class() -> None:
    r = HttpRecorder()
    r.observe("GET", "/api/v1/pbs/{pbs_id}", 200, 0.02)
    r.observe("GET", "/api/v1/pbs/{pbs_id}", 404, 0.03)
    r.observe("GET", "/api/v1/pbs/{pbs_id}", 200, 0.04)
    out = render(r.metrics())
    assert (
        'bpms_http_requests_total{method="GET",route="/api/v1/pbs/{pbs_id}",status_class="2xx"} 2'
        in out
    )
    assert (
        'bpms_http_requests_total{method="GET",route="/api/v1/pbs/{pbs_id}",status_class="4xx"} 1'
        in out
    )


def test_histogram_buckets_are_cumulative_and_end_with_inf_sum_and_count() -> None:
    r = HttpRecorder(buckets=(0.1, 1.0))
    for s in (0.05, 0.5, 5.0):
        r.observe("GET", "/x", 200, s)
    out = render(r.metrics())
    b = {
        line.split("le=")[1].split('"')[1]: line.rsplit(" ", 1)[1]
        for line in out.splitlines()
        if "_bucket" in line
    }
    assert b == {"0.1": "1", "1": "2", "+Inf": "3"}
    assert (
        "bpms_http_request_duration_seconds_count" in out
        and 'bpms_http_request_duration_seconds_sum{method="GET",route="/x"} 5.55' in out
    )


def test_empty_recorder_renders_headers_only() -> None:
    out = render(HttpRecorder().metrics())
    assert out.count("# TYPE") == 2 and "bpms_http_requests_total{" not in out


def test_route_template_recovers_the_router_prefix_and_never_records_ids() -> None:
    assert (
        route_template("/api/v1/pbs/999999", "/pbs/{pbs_id}") == "/api/v1/pbs/{pbs_id}"
    )  # relative path from the inner router
    assert route_template("/api/v1/entries/bulk", "/entries/bulk") == "/api/v1/entries/bulk"
    assert (
        route_template("/api/v1/pbs/999999", "/api/v1/pbs/{pbs_id}") == "/api/v1/pbs/{pbs_id}"
    )  # already complete: unchanged
    assert (
        route_template("/api/v1/pbs/7/", "/pbs/{pbs_id}") == "/api/v1/pbs/{pbs_id}"
    )  # trailing slash
    assert route_template("/health", "/health") == "/health"


def test_route_template_does_not_invent_a_prefix_when_static_segments_disagree() -> None:
    assert route_template("/api/v1/zones/5", "/pbs/{pbs_id}") == "/pbs/{pbs_id}"
    assert (
        route_template("/anything/at/all", None) == "unmatched"
        and route_template("/x", "") == "unmatched"
    )
    assert "999999" not in route_template("/api/v1/pbs/999999", "/pbs/{pbs_id}")
