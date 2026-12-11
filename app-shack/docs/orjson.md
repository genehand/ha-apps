# JSON: orjson → meteorjson

`orjson` has **unpatched** critical vulnerabilities — code execution while
serializing, and a key-cache collision that lets a deserialization rewrite the
values a *different* `loads` call returns — and the maintainer declined to fix
them ([advisory](https://blog.trailofbits.com/2026/12/10/unpatched-critical-vulnerabilities-in-orjson/)).
Affected: everything from 3.10.6 through 3.13.0, so downgrading is not a fix.

It is not a library we chose. Home Assistant decodes all untrusted JSON with it
(`homeassistant/util/json.py`, `helpers/json.py` — `json_loads`, `load_json`,
`json_bytes`, `Fragment`, `OPT_NON_STR_KEYS`) and `webrtc-models` reaches it
through `mashumaro.mixins.orjson`; both sit above the shim's upstream tier, so
the vulnerability is on the MQTT bridge's, the websocket API's and every
integration's JSON path.

## Upstream already swapped it — the pin is the fix

`homeassistant==2026.12.2` (PR
[#197772](https://github.com/home-assistant/core/pull/197772)) requires
`meteorjson==3.13.0` and `meteorjson-orjson==0.1.0` next to `orjson`. Trail of
Bits' fork is API-compatible with orjson 3.13, and `meteorjson-orjson` ships a
`.pth` that runs at `site` startup and inserts a `sys.meta_path` finder, so
**every** `import orjson` in the venv — HA's, mashumaro's, an integration's —
returns `meteorjson` instead. HA's source still says `import orjson`; the wheel
diff between 12.1 and 12.2 is dependency-only for these modules.

Two consequences worth knowing:

- **The vulnerable extension is still installed.** Upstream keeps
  `orjson==3.13.0` as a requirement; the fork shadows it at import time. So an
  image scanner will still report the orjson CVEs against the app — that is
  expected, and the shadowing is what makes it unreachable. (If the noise ever
  matters, `[tool.uv] exclude-dependencies = ["orjson"]` drops the bytes, but the
  runtime `uv pip install` of integration requirements would put them back, and a
  future HA that changes the mechanism would then fail to boot. Not worth it by
  default.)
- **This is a downgrade trap.** Anything below `2026.12.2` — a rolled-back pin, a
  restored old lock, an `uv lock --upgrade-package homeassistant` gone sideways —
  silently reinstates an exploitable JSON path. Run
  `uv tree --frozen --invert --package meteorjson` if you are unsure.

## What the shim has to keep working

Nothing in `shim/` implements the swap; a hand-rolled redirect there would be too
late anyway (`homeassistant.util.json` imports orjson during
`setup_import_patching()`). The shim's job is to not undo it:

- do not pin below `homeassistant==2026.12.2` in `pyproject.toml`;
- keep the `.pth` — it lives at the top of site-packages, so
  `scripts/prune_homeassistant.py` (which only deletes under `homeassistant/`)
  leaves it alone, but a future "prune stray files" pass must skip `*.pth`;
- `meteorjson` is only supported until **2027-05-31**, and HA will move again
  (stdlib `json` or `pydantic_core`). When that bump lands, this document and
  `tests/test_orjson_replacement.py` are the things to delete.

## The test is the guard

`tests/test_orjson_replacement.py` asserts the *effect*: `import orjson` yields
`meteorjson` in a fresh interpreter (the ordering-sensitive part — it works in
the test process for the wrong reasons otherwise), HA's helpers decode through
it, and the advisory's two-`loads` cache poisoning case returns the right keys.
A pin downgrade, a dropped `meteorjson-orjson` requirement or a `sys.meta_path`
change all fail it with a message naming the cause.

Verify by hand:

```bash
cd app-shack/rootfs/app
uv run python -c 'import orjson; print(orjson.__name__, orjson.__file__)'
# meteorjson /…/site-packages/meteorjson/__init__.py
uv tree --frozen --invert --package meteorjson   # homeassistant
```
