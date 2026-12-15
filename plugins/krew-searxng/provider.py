"""SearXNG search via a user-hosted instance (``/search?format=json``).

Search-only — SearXNG aggregates upstream engines but does not fetch URLs.
Env: ``SEARXNG_URL=http://localhost:8080``.

Krew's own plugin (was Hermes patch 220, 2026-10-06; moved out of Hermes's tree in part L8): queries go out as plain
keywords, paced machine-wide, with engines that push back (CAPTCHA / 429) rested - see ``guard.py`` beside this file.
Selected with ``web.search_backend: searxng-krew``. Off: ``HERMES_SEARXNG_GUARD=0``.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from . import guard
from plugins.web._common import BaseWebSearchProvider, http_get_json, provider_env, search_fail, search_ok, setup_schema, titled_rows

logger = logging.getLogger(__name__)


class KrewSearXNGWebSearchProvider(BaseWebSearchProvider):
    """Search via a user-hosted SearXNG instance."""

    NAME = "searxng-krew"
    DISPLAY_NAME = "SearXNG (Krew-paced)"
    KEY_ENV = "SEARXNG_URL"

    def search(self, query: str, limit: int = 5) -> dict[str, Any]:
        base_url = provider_env("SEARXNG_URL").rstrip("/")
        if not base_url:
            return search_fail("SEARXNG_URL is not set")
        if not guard.enabled():
            return self._fetch(base_url, {"q": query, "format": "json", "pageno": 1}, query, limit)[0]
        # plain keywords, paced, engines that push back benched.
        plain = guard.plain_query(query)
        if not plain:
            return search_fail("The query is empty once search operators (site:, r/, quotes, -term) are removed; "
                               "search with plain keywords.")
        if plain != query.strip():
            logger.info("SearXNG query made plain: %r -> %r", query, plain)
        g = guard.Guard()
        try:
            verdict, value = g.before(plain, limit)
        except Exception as exc:  # noqa: BLE001 - a broken guard never breaks search
            logger.warning("SearXNG guard unavailable (%s); searching unpaced", exc)
            return self._fetch(base_url, {"q": plain, "format": "json", "pageno": 1}, plain, limit)[0]
        if verdict == "cached":
            logger.info("SearXNG search '%s': %d results from the local cache", plain, len(value))
            return search_ok(value)
        if verdict == "wait_fail":
            logger.info("SearXNG search '%s' held: %s", plain, value)
            return search_fail(value)
        params: Dict[str, Any] = {"q": plain, "format": "json", "pageno": 1}
        try:
            engines = guard.engines_param(g.general_engines(lambda: self._general_engines(base_url)) if value else None,
                                          value)
        except Exception:  # noqa: BLE001
            engines = None
        if engines:
            params["engines"] = engines
            logger.info("SearXNG resting engines %s", ",".join(value))
        result, data, status = self._fetch(base_url, params, plain, limit)
        try:
            g.after(plain, limit, data=data, status=status,
                    results=(result.get("data") or {}).get("web") if result.get("success") else None)
        except Exception as exc:  # noqa: BLE001
            logger.debug("SearXNG guard record failed: %s", exc)
        return result

    def _fetch(self, base_url: str, params: Dict[str, Any], query: str, limit: int):
        """(search_ok/search_fail dict, raw JSON or None, HTTP status of a failed request or None)."""
        data, failure = http_get_json(
            "SearXNG", f"{base_url}/search", params=params,
            headers={"Accept": "application/json"}, timeout=15, logger=logger, reach_target=f"SearXNG at {base_url}",
        )
        if failure is not None:
            m = re.search(r"HTTP (\d{3})", str(failure.get("error", "")))
            return failure, None, int(m.group(1)) if m else None
        raw_results = data.get("results", [])
        # SearXNG may return a score field; sort descending and cap to limit.
        sorted_results = sorted(raw_results, key=lambda r: float(r.get("score", 0)), reverse=True)[:limit]
        web_results = titled_rows(sorted_results, "content")
        logger.info("SearXNG search '%s': %d results (from %d raw, limit %d)", query, len(web_results), len(raw_results), limit)
        return search_ok(web_results), data, None

    @staticmethod
    def _general_engines(base_url: str) -> Optional[List[str]]:
        """Enabled engines in SearXNG's ``general`` category (its default search), from ``/config``."""
        data, failure = http_get_json("SearXNG", f"{base_url}/config", params={}, headers={"Accept": "application/json"},
                                      timeout=5, logger=logger)
        if failure is not None or not isinstance(data, dict):
            return None
        names = [str(e.get("name")) for e in data.get("engines") or []
                 if e.get("enabled") and "general" in (e.get("categories") or [])]
        return names or None

    def get_setup_schema(self) -> dict[str, Any]:
        return setup_schema(
            "SearXNG", "free · self-hosted", "Free, privacy-respecting metasearch. Point SEARXNG_URL at your instance.",
            "SEARXNG_URL", "SearXNG instance URL (e.g. http://localhost:8080)", "https://searx.space/",
        )
