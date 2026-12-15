import threading
from typing import Dict, Iterable, Optional, Set
from urllib.parse import urlsplit

from cachetools import TTLCache

_REGISTRY_LOCK = threading.RLock()
_REPORT_CITATIONS: TTLCache = TTLCache(maxsize=512, ttl=3600)


def _normalize_url(url: str) -> str:
    return (url or "").strip().rstrip("/").lower()


def _normalize_report_id(report_id: Optional[str]) -> str:
    return (report_id or "").strip().lower()


def _is_http_url(url: str) -> bool:
    norm = _normalize_url(url)
    if not (norm.startswith("http://") or norm.startswith("https://")):
        return False
    return bool(urlsplit(norm).netloc)


_RAW_CURATED_REPORT_URLS: Dict[str, tuple[str, ...]] = {
    "baal-jinn-prophet-sulaiman": (
        "https://doi.org/10.1163/ej.9789004153486.i-856",
        "https://books.google.com/books?id=yZ0qBgAAQBAJ",
        "https://www.perseus.tufts.edu/hopper/text?doc=Perseus:text:1999.01.0146:book=8:whiston+chapter=2:whiston+section=5",
        "https://www.perseus.tufts.edu",
        "https://quran.com/34/12-14",
        "https://quran.com/34",
        "https://archive.org/details/TafsirIbnKathir_201602",
        "https://archive.org",
        "https://sacred-texts.com/chr/testsol.htm",
        "https://sacred-texts.com",
    ),
    "jinn-mesopotamian-roots": (
        "https://doi.org/10.4324/9780203455685",
        "https://books.google.com/books?id=0gU9DwAAQBAJ",
        "https://archive.org/details/religionexplaine00boye",
        "https://www.britishmuseum.org/collection/object/W_K-2507",
        "https://cdli.mpiwg-berlin.mpg.de/artifacts/383168",
        "https://gallica.bnf.fr/ark:/12148/btv1b84061805",
        "https://quran.com/72/1-3",
        "https://quran.com/72",
        "https://sacred-texts.com/grim/index.htm",
        "https://archive.org/details/shams-al-maarif-al-kubra",
    ),
    "hermes-trismegistus-emerald-tablet": (
        "https://doi.org/10.1017/CBO9780511707292",
        "https://books.google.com/books?id=0s5DAAAAcAAJ",
        "https://gallica.bnf.fr/ark:/12148/btv1b10035882w",
        "https://gallica.bnf.fr",
        "https://www.perseus.tufts.edu/hopper/text?doc=Perseus:text:1999.02.0106",
        "https://www.perseus.tufts.edu",
        "https://webapp1.dlib.indiana.edu/newton/reference/emerald.do",
        "https://cudl.lib.cam.ac.uk/view/MS-KEYNES-00028/1",
    ),
    "john-dee-enochian-scrying": (
        "https://doi.org/10.15184/aqy.2021.132",
        "https://www.cambridge.org/core/journals/antiquity/article/mirror-of-john-dee",
        "https://www.bl.uk/collection-items/john-dees-spiritual-diaries",
        "https://www.bl.uk",
        "https://archive.org/details/daemonologieinfe00jame",
        "https://archive.org",
        "https://sacred-texts.com/oto/index.htm",
        "https://sacred-texts.com",
    ),
}

CURATED_REPORT_URLS: Dict[str, Set[str]] = {
    report_id: {_normalize_url(u) for u in urls if _is_http_url(u)}
    for report_id, urls in _RAW_CURATED_REPORT_URLS.items()
}


def register_report_citations(report_id: str, urls: Iterable[str]) -> None:
    """Register verified HTTP(S) citation URLs owned by the given report_id."""
    norm_id = _normalize_report_id(report_id)
    if not norm_id:
        return
    clean_urls = {_normalize_url(u) for u in (urls or ()) if u and _is_http_url(u)}
    if not clean_urls:
        return
    with _REGISTRY_LOCK:
        existing = set(_REPORT_CITATIONS.get(norm_id) or ())
        existing.update(clean_urls)
        _REPORT_CITATIONS[norm_id] = existing


def is_citation_url_owned(report_id: Optional[str], url: str) -> bool:
    """
    Verify that `url` is an HTTP(S) URL owned by `report_id` via either
    CURATED_REPORT_URLS or the dynamic TTL citation registry.
    """
    norm_id = _normalize_report_id(report_id)
    if not norm_id or not _is_http_url(url):
        return False
    norm_url = _normalize_url(url)
    curated = CURATED_REPORT_URLS.get(norm_id)
    if curated and norm_url in curated:
        return True
    with _REGISTRY_LOCK:
        dynamic = _REPORT_CITATIONS.get(norm_id)
        return bool(dynamic and norm_url in dynamic)


def clear_citation_registry() -> None:
    """Clear dynamic registered citations while preserving CURATED_REPORT_URLS."""
    with _REGISTRY_LOCK:
        _REPORT_CITATIONS.clear()
