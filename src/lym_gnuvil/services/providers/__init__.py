from lym_gnuvil.schemas import ProviderName
from lym_gnuvil.services.fetcher import Fetcher
from lym_gnuvil.services.providers.base import FoundPage, Provider
from lym_gnuvil.services.providers.wikipedia import WikipediaProvider

__all__ = ["FoundPage", "Provider", "make_provider"]


def make_provider(name: ProviderName, fetcher: Fetcher, wikipedia_language: str = "ko") -> Provider:
    if name == "wikipedia":
        return WikipediaProvider(fetcher, language=wikipedia_language)
    raise ValueError(f"Unknown provider {name!r}")
