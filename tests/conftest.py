import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def pytest_collection_modifyitems(items):
    # The socket tripwire runs first, before other tests load grammars;
    # later, those loads would be cache hits. Importing the language
    # pack itself loads its YAML grammar, so that one is always cached.
    items.sort(key=lambda item: item.path.name != "test_socket_tripwire.py")
