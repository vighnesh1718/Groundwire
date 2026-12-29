from __future__ import annotations

from collections import defaultdict


class MetricsRegistry:
    """Lightweight dependency-free Prometheus text-format metrics registry."""

    def __init__(self) -> None:
        self._counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)
        self._gauges: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)
        self._help: dict[str, tuple[str, str]] = {}

    def inc(self, name: str, value: float = 1.0, *, help_text: str = "", **labels: str) -> None:
        if name not in self._help:
            self._help[name] = ("counter", help_text or f"Counter for {name}")
        key = (name, tuple(sorted(labels.items())))
        self._counters[key] += float(value)

    def set_gauge(self, name: str, value: float, *, help_text: str = "", **labels: str) -> None:
        if name not in self._help:
            self._help[name] = ("gauge", help_text or f"Gauge for {name}")
        key = (name, tuple(sorted(labels.items())))
        self._gauges[key] = float(value)

    def observe_duration(self, name: str, seconds: float, **labels: str) -> None:
        self.inc(f"{name}_sum", max(0.0, seconds), help_text=f"Total duration for {name}", **labels)
        self.inc(f"{name}_count", 1.0, help_text=f"Observation count for {name}", **labels)

    def reset(self) -> None:
        self._counters.clear()
        self._gauges.clear()

    def render_prometheus(self) -> str:
        lines: list[str] = []
        emitted_headers: set[str] = set()

        def format_labels(labels: tuple[tuple[str, str], ...]) -> str:
            if not labels:
                return ""
            parts = []
            for k, v in labels:
                escaped = str(v).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')
                parts.append(f'{k}="{escaped}"')
            return "{" + ",".join(parts) + "}"

        for store in (self._counters, self._gauges):
            for (name, labels), value in sorted(store.items()):
                if name not in emitted_headers:
                    emitted_headers.add(name)
                    metric_type, help_text = self._help.get(name, ("counter", name))
                    lines.append(f"# HELP {name} {help_text}")
                    lines.append(f"# TYPE {name} {metric_type}")
                lines.append(f"{name}{format_labels(labels)} {value:g}")

        return "\n".join(lines) + ("\n" if lines else "")
