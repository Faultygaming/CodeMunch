"""Core module."""
from pkg.utils import format_value, MAX_RETRIES
import json

DEFAULT_LIMIT = 100
PI = 3.14159

def compute(x: int, y: int = 5) -> int:
    """Return the sum of x and y."""
    return x + y

async def fetch_async(url: str) -> dict:
    """Async fetch helper."""
    return {"url": url}

@staticmethod
def standalone_decorated(value):
    """A standalone with a decorator."""
    return value

class Calculator:
    """A simple calculator."""

    def __init__(self, base: int = 0):
        self.base = base

    def add(self, x: int) -> int:
        """Add x to base."""
        return self.base + x

    @classmethod
    def from_string(cls, s: str) -> "Calculator":
        """Build from string."""
        return cls(int(s))

    class Inner:
        """Nested class."""
        def helper(self):
            return 42
