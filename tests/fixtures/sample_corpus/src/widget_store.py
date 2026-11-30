"""In-memory widget store used by the sample service's test fixtures."""

from __future__ import annotations

DEFAULT_CAPACITY = 1000


def make_widget_id(name: str, counter: int) -> str:
    """Builds a deterministic widget id from a name and a counter."""

    return f"{name.lower().replace(' ', '-')}-{counter}"


class WidgetStore:
    """A simple in-memory store for widgets, keyed by id."""

    def __init__(self, capacity: int = DEFAULT_CAPACITY) -> None:
        self.capacity = capacity
        self._widgets: dict[str, dict[str, object]] = {}

    def add(self, widget_id: str, data: dict[str, object]) -> None:
        if len(self._widgets) >= self.capacity:
            raise RuntimeError("widget store is full")
        self._widgets[widget_id] = data

    def get(self, widget_id: str) -> dict[str, object] | None:
        return self._widgets.get(widget_id)

    def remove(self, widget_id: str) -> bool:
        return self._widgets.pop(widget_id, None) is not None

    def count(self) -> int:
        return len(self._widgets)
