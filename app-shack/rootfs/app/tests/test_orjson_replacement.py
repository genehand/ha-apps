"""``import orjson`` must resolve to ``meteorjson``, not the vulnerable original.

orjson has unpatched critical vulnerabilities (code execution while serializing,
and a deserialization cache poisoning that lets one payload rewrite the keys a
later ``loads`` call returns) and the maintainer declined to fix them:
https://blog.trailofbits.com/2026/12/10/unpatched-critical-vulnerabilities-in-orjson/

Home Assistant decodes every untrusted payload with it (``util/json.py``,
``helpers/json.py``), and ``webrtc-models`` reaches it through
``mashumaro.mixins.orjson``, so the shim does not get to choose the library.
Since ``homeassistant==2026.12.2`` HA requires ``meteorjson`` +
``meteorjson-orjson``, and that second package ships a ``.pth`` hook which
redirects every ``import orjson`` in the venv to the fork (HA's imports,
mashumaro's, integrations', ours).

Everything here is about the *effect* surviving, not about our own code: the
redirect has to come from ``site`` startup, because HA imports orjson at module
scope long before ``shim/import_patch.py`` runs, and it has to be a
``sys.meta_path`` entry, because the real ``orjson`` extension is still installed
(HA keeps it as a requirement). Pruning, a shape change in the wheel, or a pin
downgrade all break it silently -- hence the fresh-interpreter assertions.
"""

import importlib.metadata
import subprocess
import sys
from pathlib import Path

# Add the app directory to the path
sys.path.insert(0, str(Path(__file__).parent.parent))


def _run(code: str) -> str:
    """Run ``code`` in a fresh interpreter from this venv, return stdout."""
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def test_orjson_resolves_to_meteorjson():
    """The fork, not the original, in this process too."""
    import orjson

    assert orjson.__name__ == "meteorjson", (
        f"import orjson resolved to {orjson.__name__!r} at {orjson.__file__}. "
        f"The vulnerable original is back: check that homeassistant>=2026.12.2 "
        f"(which requires meteorjson + meteorjson-orjson) is what is installed."
    )


def test_fresh_process_redirects_orjson():
    """The redirect comes from a ``.pth`` at site startup, not from shim code."""
    assert _run("import orjson; print(orjson.__name__)") == "meteorjson"


def test_fork_distributions_are_installed():
    """The pin, not a stray import hook, is what puts meteorjson in the venv."""
    importlib.metadata.version("meteorjson")
    importlib.metadata.version("meteorjson-orjson")


def test_home_assistant_json_helpers_use_the_fork():
    """HA's own JSON helpers exercise the fork's orjson-3.13 API surface."""
    out = _run(
        "import homeassistant.util.json as u, homeassistant.helpers.json as h, orjson\n"
        "print(orjson.__name__, u.json_loads(b'{\"a\":1}'), h.json_bytes({'a':1}).decode())"
    )
    assert out == "meteorjson {'a': 1} {\"a\":1}"


def test_deserialization_cache_poisoning_is_fixed():
    """The advisory's key-cache collision no longer leaks across ``loads`` calls.

    orjson 3.13.0 decodes the second object as ``{"admin": True}``, because a
    weak hash let the attacker-chosen key overwrite a cached ``admin`` entry.
    """
    import orjson

    assert orjson.loads(b'{"admin":false}') == {"admin": False}
    assert orjson.loads(b'{"group:tkim2bobgfja6gmln7n":true}') == {
        "group:tkim2bobgfja6gmln7n": True
    }
