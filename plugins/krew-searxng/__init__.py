"""krew-searxng: the paced SearXNG backend, in Krew's own folder."""
from __future__ import annotations
from .provider import KrewSearXNGWebSearchProvider


def register(ctx) -> None:
    ctx.register_web_search_provider(KrewSearXNGWebSearchProvider())
