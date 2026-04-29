"""Utils module."""
from typing import Any
import os.path as path_mod

MAX_RETRIES = 3

def format_value(v: Any) -> str:
    """Stringify v."""
    return str(v)

def _private_helper():
    return None
