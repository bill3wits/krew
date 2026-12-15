"""Part L8 step 2a: Krew patch 220 (the SearXNG query guard) is Krew's own plugin, plugins/krew-searxng, loaded by
Hermes as a web-search provider (`searxng-krew`) from $HERMES_HOME/plugins/web/. The guard half is pure and always runs;
the provider half imports Hermes's `plugins.web._common`, so it runs only with KREW_L8_STOCK_TREE (a stock Hermes
checkout) on the path. The cases are the ones patch 220 carried, moved unchanged (they passed against the patched tree)."""
import importlib.util
import os
import sys
from pathlib import Path

import pytest

PLUG = Path(__file__).resolve().parents[1] / "plugins" / "krew-searxng"
TREE = os.environ.get("KREW_L8_STOCK_TREE", "")


def _load_guard():
    spec = importlib.util.spec_from_file_location("krew_searxng_guard_t", PLUG / "guard.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


guard = _load_guard()


def _load_provider():
    if not (TREE and Path(TREE, "plugins", "web", "_common.py").is_file()):
        pytest.skip("set KREW_L8_STOCK_TREE (a stock Hermes checkout) for the provider cases")
    sys.path.insert(0, TREE)
    for k in [k for k in sys.modules if k == "plugins" or k.startswith("plugins.")]:
        del sys.modules[k]
    spec = importlib.util.spec_from_file_location("krew_searxng_plugin", PLUG / "__init__.py",
                                                  submodule_search_locations=[str(PLUG)])
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    prov = importlib.import_module("krew_searxng_plugin.provider")
    return m, prov


@pytest.mark.parametrize("raw, plain", [
    ("site:github.com hermes agent", "github hermes agent"),
    ("site:en.wikipedia.org SearXNG", "wikipedia SearXNG"),
    ("r/LocalLLaMA best local model", "LocalLLaMA reddit best local model"),
    ('"voice assistant" latency', "voice assistant latency"),
    ('intitle:"release notes" hermes', "release notes hermes"),
    ("hermes OR crissa -pinterest -site:pinterest.com filetype:pdf", "hermes crissa"),
    ("site:reddit.com/r/selfhosted searxng captcha", "reddit selfhosted searxng captcha"),
    ("plain words stay put", "plain words stay put"),
    ("Crissa crissa CRISSA voice", "Crissa voice"),
])
def test_plain_query_strips_operators(raw, plain):
    assert guard.plain_query(raw) == plain


def test_plain_query_caps_words():
    assert len(guard.plain_query(" ".join(f"w{i}" for i in range(40))).split()) == guard.MAX_WORDS


def test_pushback_counts_live_refusals_not_suspensions():
    data = {"unresponsive_engines": [["brave", "Suspended: too many requests"], ["duckduckgo", "CAPTCHA"],
                                     ["startpage", "Suspended: CAPTCHA"], ["qwant", "too many requests"],
                                     ["wikipedia", "HTTP error"]]}
    assert guard.pushback_engines(data) == ["duckduckgo", "qwant"]
    assert guard.suspended_engines(data) == ["brave", "startpage"]


class Clock:
    def __init__(self, t: float = 1000.0):
        self.t = t
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.t += s


@pytest.fixture
def g(tmp_path):
    c = Clock()
    return guard.Guard(path=tmp_path / "state.json", clock=c, sleep=c.sleep), c


def test_same_plain_query_is_served_from_cache(g):
    gd, c = g
    assert gd.before("hermes agent", 5) == ("go", [])
    gd.after("hermes agent", 5, data={"results": []}, results=[{"title": "a"}])
    c.t += 30
    assert gd.before("hermes agent", 5) == ("cached", [{"title": "a"}])


def test_outgoing_queries_are_spaced(g):
    gd, c = g
    assert gd.before("one", 5)[0] == "go"
    assert gd.before("two", 5)[0] == "go"
    assert c.slept and abs(c.slept[0] - guard.MIN_GAP) < 1e-6


def test_budget_per_minute_fails_fast(g):
    gd, c = g
    for i in range(guard.PER_MIN):
        assert gd.before(f"q{i}", 5)[0] == "go"
    verdict, why = gd.before("one more", 5)
    assert verdict == "wait_fail" and "budget" in why
    c.t += 61
    assert gd.before("one more", 5)[0] == "go"


def test_engine_that_pushes_back_is_rested_then_returns(g):
    gd, c = g
    gd.before("a", 5)
    gd.after("a", 5, data={"results": [{"engines": ["bing"]}], "unresponsive_engines": [["duckduckgo", "CAPTCHA"]]})
    c.t += 5
    assert gd.before("b", 5) == ("go", ["duckduckgo"])
    c.t += guard.ENGINE_BASE_S + 1
    assert gd.before("c", 5) == ("go", [])
    # a second refusal rests it twice as long
    gd.after("c", 5, data={"results": [], "unresponsive_engines": [["duckduckgo", "CAPTCHA"]]})
    c.t += guard.ENGINE_BASE_S + 1
    assert gd.before("d", 5) == ("go", ["duckduckgo"])
    # answering again clears it
    gd.after("d", 5, data={"results": [{"engines": ["duckduckgo"]}]})
    c.t += 2
    assert gd.before("e", 5) == ("go", [])


def test_searxng_429_backs_everything_off(g):
    gd, c = g
    gd.before("a", 5)
    gd.after("a", 5, status=429)
    c.t += 1
    verdict, why = gd.before("b", 5)
    assert verdict == "go" and c.slept  # 5 s cooldown -> 4 s wait fits MAX_WAIT
    gd.after("b", 5, status=429)          # second strike: 10 s
    c.t += 1
    verdict, why = gd.before("c", 5)
    assert verdict == "wait_fail" and "backing off" in why


def test_engines_param_leaves_benched_out():
    assert guard.engines_param(["bing", "duckduckgo", "wikipedia"], ["duckduckgo"]) == "bing,wikipedia"
    assert guard.engines_param(["bing"], []) is None
    assert guard.engines_param(None, ["duckduckgo"]) is None


# --- the provider ---------------------------------------------------------------------------------

@pytest.fixture
def provider(monkeypatch, tmp_path):
    _m, prov = _load_provider()
    monkeypatch.setenv("SEARXNG_URL", "http://127.0.0.1:8080")
    monkeypatch.setenv("HERMES_SEARXNG_GUARD_STATE", str(tmp_path / "guard.json"))
    monkeypatch.setattr(guard, "MIN_GAP", 0.0)
    monkeypatch.setattr(prov, "provider_env",
                        lambda name: "http://127.0.0.1:8080" if name == "SEARXNG_URL" else "")
    calls: list[tuple[str, dict]] = []
    replies: dict[str, object] = {}

    def fake_get(label, url, *, params, headers, timeout, logger, reach_target=None):
        calls.append((url, dict(params)))
        r = replies.get(url.rsplit("/", 1)[-1])
        if isinstance(r, dict) and "error" in r:
            return None, r
        return r, None

    monkeypatch.setattr(prov, "http_get_json", fake_get)
    return prov.KrewSearXNGWebSearchProvider(), calls, replies


def test_provider_sends_plain_query_and_caches(provider):
    p, calls, replies = provider
    replies["search"] = {"results": [{"title": "T", "url": "https://x", "content": "c", "engines": ["bing"]}]}
    out = p.search("site:github.com hermes agent", 5)
    assert out["success"] and out["data"]["web"][0]["url"] == "https://x"
    assert calls[0][1]["q"] == "github hermes agent"
    assert p.search("site:github.com  hermes   agent", 5)["data"]["web"][0]["url"] == "https://x"
    assert len(calls) == 1  # second ask came from the cache


def test_provider_rests_captcha_engine_on_next_query(provider):
    p, calls, replies = provider
    replies["search"] = {"results": [{"title": "T", "url": "u", "content": "", "engines": ["bing"]}],
                         "unresponsive_engines": [["duckduckgo", "CAPTCHA"]]}
    replies["config"] = {"engines": [{"name": "bing", "enabled": True, "categories": ["general"]},
                                     {"name": "duckduckgo", "enabled": True, "categories": ["general"]},
                                     {"name": "flickr", "enabled": True, "categories": ["images"]}]}
    p.search("first", 5)
    p.search("second", 5)
    search_calls = [c for c in calls if c[0].endswith("/search")]
    assert "engines" not in search_calls[0][1]
    assert search_calls[1][1]["engines"] == "bing"


def test_provider_operator_only_query_fails_plainly(provider):
    p, calls, _ = provider
    out = p.search('-site:pinterest.com filetype:pdf', 5)
    assert out["success"] is False and "plain keywords" in out["error"]
    assert calls == []


def test_provider_guard_off_sends_raw(provider, monkeypatch):
    p, calls, replies = provider
    monkeypatch.setenv("HERMES_SEARXNG_GUARD", "0")
    replies["search"] = {"results": []}
    p.search("site:github.com hermes", 5)
    assert calls[0][1]["q"] == "site:github.com hermes"


def test_the_plugin_registers_one_provider_named_searxng_krew():
    _m, prov = _load_provider()
    got = []

    class Ctx:
        def register_web_search_provider(self, p):
            got.append(p)
    _m.register(Ctx())
    assert [p.NAME for p in got] == ["searxng-krew"]


def test_the_manifest_is_a_user_backend_plugin():
    text = (PLUG / "plugin.yaml").read_text(encoding="utf-8")
    assert "kind: backend" in text and "searxng-krew" in text and "name: krew-searxng" in text
