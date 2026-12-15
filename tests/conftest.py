import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def pytest_collection_modifyitems(items):
    # The socket tripwire runs first, while no grammar is loaded yet;
    # later, every grammar load would be a cache hit.
    items.sort(key=lambda item: item.path.name != "test_socket_tripwire.py")
