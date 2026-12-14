"""Report helpers for the fixture."""
from collections import OrderedDict
import json as js

PAGE_SIZE = 20


def render(rows):
    """Render rows as text."""
    return "\n".join(rows)


class Report:
    """A report."""

    @property
    def title(self):
        return "t"

    @title.setter
    def title(self, value):
        self._title = value

    class Section:
        def lines(self):
            return []
