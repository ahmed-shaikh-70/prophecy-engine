from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import urlsplit

from . import storage

DEFAULT_CITATION_TTL_SECONDS = 7 * 86400


def _normalize_url(url: str) -> str:
    return (url or "").strip().rstrip("/").lower()


def _normalize_report_id(report_id: Optional[str]) -> str:
    return (report_id or "").strip().lower()


def _is_http_url(url: Optional[str]) -> bool:
    raw = (url or "").strip()
    if not raw:
        return False
    low = raw.lower()
    if not (low.startswith("http://") or low.startswith("https://")):
        return False
    return bool(urlsplit(raw).netloc)


_RAW_CURATED_REPORT_URLS: Dict[str, Tuple[str, ...]] = {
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

CURATED_REPORT_CONTEXT_SUMMARIES: Dict[str, str] = {
    "baal-jinn-prophet-sulaiman": (
        'In Near Eastern religious history and comparative demonology, "Baal" (Northwest Semitic: Ba\'al, meaning "Lord/Master") '
        "was originally the chief storm and fertility deity of the ancient Canaanites and Phoenicians. "
        "The concept of \"Baal\" being a jinn or demon subjugated by Prophet Sulaiman (King Solomon) is the result of a two-stage historical syncretism: "
        "ancient Canaanite storm-god Ba'al Hadad was polemically demonized into Beelzebub/Beelzeboul, and Hellenistic pseudepigrapha "
        "(The Testament of Solomon, c. 1st-3rd century CE) depicted Solomon binding Beelzeboul with a signet ring. "
        "In canonical Islamic scripture (Qur'an Surah Saba 34:12-14 and Surah Sad 38:36-38), Prophet Sulaiman was granted divine dominion over the Jinn "
        "and rebellious Shayateen, though classical exegesis (Ibn Kathir, Al-Tabari) strictly distinguishes historical Canaanite Ba'al worship from the subjection of the Jinn."
    ),
    "jinn-mesopotamian-roots": (
        "Comparative linguistics, cuneiform tablet catalogs, and Semitic epigraphy reveal that the entity class known as \"Jinn\" "
        "represents a syncretic evolutionary continuum. While 7th-century Islamic scripture codified and theologicalized the Jinn as morally accountable beings "
        "created of smokeless fire (marijin min nar), their behavioral archetypes, desert liminality, and apotropaic traditions intersect with pre-Islamic "
        "Arabian folklore, Palmyrene tutelary Ginnaye, and Mesopotamian demonological taxons (Utukku Lemnutu and Gallu). "
        "Modern cognitive anthropology models spirit encounters via Hypersensitive Agency Detection (HADD)."
    ),
    "hermes-trismegistus-emerald-tablet": (
        "Historical, philological, and papyrological consensus establishes that Hermes Trismegistus (\"Thrice-Greatest Hermes\") was a composite Greco-Egyptian "
        "persona blending the Greek god Hermes with the Egyptian god Thoth (Djehuty). Hellenistic writers in Roman Alexandria (1st-3rd century CE) "
        "authored the Corpus Hermeticum (dated by Isaac Casaubon in 1614). The Emerald Tablet (Tabula Smaragdina) and its axiom \"As above, so below\" "
        "first survive in 8th-century Arabic manuscripts of Kitab Sirr al-Khaliqa (Pseudo-Apollonius of Tyana / Balinas) and later influenced Sir Isaac Newton."
    ),
    "john-dee-enochian-scrying": (
        "Dr. John Dee (1527-1608/9), mathematician and adviser to Queen Elizabeth I, partnered with scryer Edward Kelley between 1582 and 1589 to conduct "
        "angelic scrying sessions recorded in Sloane MSS 3188 & 3191, transcribing the constructed Enochian language and 48 Angelic Calls. "
        "Portable X-ray fluorescence (pXRF) analysis published in Antiquity (2021) proved Dee's black scrying mirror in the British Museum was carved "
        "from volcanic obsidian sourced from Sierra de Pachuca, Mexico, originally an Aztec ritual mirror dedicated to Tezcatlipoca."
    ),
}

CURATED_REPORT_CITATIONS: Dict[str, List[Dict[str, Any]]] = {
    "baal-jinn-prophet-sulaiman": [
        {
            "id": "acad-baal-1",
            "title": "The Ugaritic Baal Cycle (KTU 1.1-1.6)",
            "authorOrSource": "Smith, Mark S. & Pitard, Wayne T.",
            "work": "Supplements to Vetus Testamentum, Brill Academic",
            "yearOrEra": "2009",
            "pillar": "academic",
            "tierLabel": "Tier 1: Semitic Epigraphy & Near Eastern Archaeology",
            "stance": "Provides Context",
            "excerpt": "In the Ugaritic mythic texts, Ba'al Hadad is depicted as the Rider of the Clouds (rkb 'rpt), who descends to battle Yam and Mot.",
            "url": "https://doi.org/10.1163/ej.9789004153486.i-856",
            "sourcePlatform": "Google Books / Brill Academic",
        },
        {
            "id": "hist-baal-1",
            "title": "Jewish Antiquities, Book VIII, Chapter 2 (Solomon's Wisdom and Exorcism)",
            "authorOrSource": "Josephus, Flavius",
            "work": "Vatican Greek Codex MS 1301 / Loeb Classical Library",
            "yearOrEra": "c. 93-94 CE",
            "pillar": "historical",
            "tierLabel": "Tier 2: Classical Historiography",
            "stance": "Supports",
            "excerpt": "God also enabled him to learn that skill which expels demons, which is a science useful and sanative to men.",
            "url": "https://www.perseus.tufts.edu/hopper/text?doc=Perseus:text:1999.01.0146:book=8:whiston+chapter=2:whiston+section=5",
            "sourcePlatform": "Perseus Digital Library (Tufts University)",
        },
        {
            "id": "scrip-baal-1",
            "title": "Surah Saba (Chapter 34: Verses 12-14)",
            "authorOrSource": "Qur'anic Corpus / Uthmanic Recension",
            "work": "The Holy Qur'an, Mushaf of Medina",
            "yearOrEra": "c. 610-632 CE",
            "pillar": "scriptural",
            "tierLabel": "Tier 1: Canonical Scriptural Codex",
            "stance": "Supports",
            "excerpt": "And to Solomon We subjected the wind... and of the jinn were those who worked before him by the permission of his Lord.",
            "url": "https://quran.com/34/12-14",
            "sourcePlatform": "Quran.com Canonical Database",
        },
        {
            "id": "scrip-baal-2",
            "title": "Tafsir al-Qur'an al-Azim (Commentary on Surah Saba & Sad)",
            "authorOrSource": "Ibn Kathir (Ismail ibn Umar)",
            "work": "Darussalam Edition / Topkapi Palace MS",
            "yearOrEra": "c. 1370 CE",
            "pillar": "scriptural",
            "tierLabel": "Tier 2: Classical Islamic Exegesis",
            "stance": "Provides Context",
            "excerpt": "Sulaiman commanded the rebellious devils and jinn, forcing them to dive for pearls and carve stones for Bayt al-Maqdis.",
            "url": "https://archive.org/details/TafsirIbnKathir_201602",
            "sourcePlatform": "Internet Archive Classical Islamic Corpus",
        },
        {
            "id": "eso-baal-1",
            "title": "The Testament of Solomon (Interrogation of Beelzeboul)",
            "authorOrSource": "Anonymous Hellenistic Jewish-Christian Author",
            "work": "British Library Harley MS 5596 / BnF Paris MS Gr. 2419",
            "yearOrEra": "c. 150-250 CE",
            "pillar": "esoteric",
            "tierLabel": "Tier 3: Pseudepigraphic Hellenistic Solomonic Codex",
            "stance": "Supports",
            "excerpt": "And I Solomon summoned Beelzeboul, the prince of the demons... constrained by the seal of God.",
            "url": "https://sacred-texts.com/chr/testsol.htm",
            "sourcePlatform": "Sacred Texts Archive / British Library",
        },
    ],
    "jinn-mesopotamian-roots": [
        {
            "id": "acad-1",
            "title": "The Jinn and the Arabian Religious Landscape",
            "authorOrSource": "Hoyland, Robert G.",
            "work": "Arabia and the Arabs: From the Bronze Age to the Coming of Islam",
            "yearOrEra": "2001",
            "pillar": "academic",
            "tierLabel": "Tier 1: Peer-Reviewed Journal",
            "stance": "Supports",
            "excerpt": "The deities of the oasis dwellers, such as the Ginnaye in Palmyra, were gradually overshadowed or subordinated.",
            "url": "https://doi.org/10.4324/9780203455685",
            "sourcePlatform": "Google Books / Routledge Academic",
        },
        {
            "id": "acad-2",
            "title": "Religion Explained: The Evolutionary Origins of Religious Thought",
            "authorOrSource": "Boyer, Pascal",
            "work": "Basic Books / CNRS Cognitive Science Institute",
            "yearOrEra": "2001",
            "pillar": "academic",
            "tierLabel": "Tier 1: Cognitive Anthropology",
            "stance": "Provides Context",
            "excerpt": "Minimally counterintuitive concepts such as invisible intentional agents spread with high psychological fidelity.",
            "url": "https://archive.org/details/religionexplaine00boye",
            "sourcePlatform": "Internet Archive / Semantic Scholar",
        },
        {
            "id": "hist-1",
            "title": "Evil Demons: Utukku Lemnutu Series (Tablet 5)",
            "authorOrSource": "Ashurbanipal Royal Scribes / Edition by M.J. Geller",
            "work": "Cuneiform Inscriptions of Western Asia / Tablet BM K.2507",
            "yearOrEra": "c. 668-627 BCE",
            "pillar": "historical",
            "tierLabel": "Tier 1: Primary Cuneiform Manuscript",
            "stance": "Provides Context",
            "excerpt": "In the desert waste they lie in wait; from the ruined ditch they slip unseen.",
            "url": "https://www.britishmuseum.org/collection/object/W_K-2507",
            "sourcePlatform": "CDLI / British Museum",
        },
        {
            "id": "hist-2",
            "title": "Kitab al-Hayawan (The Book of Living Beings), Vol. VI",
            "authorOrSource": "Al-Jahiz",
            "work": "National Library of France MS Arabe 2782",
            "yearOrEra": "c. 845 CE",
            "pillar": "historical",
            "tierLabel": "Tier 2: Classical Islamic Historiography",
            "stance": "Supports",
            "excerpt": "The Arabs of the Jahiliyyah, when crossing a barren wadi at nightfall, sought refuge from the unseen dwellers.",
            "url": "https://gallica.bnf.fr/ark:/12148/btv1b84061805",
            "sourcePlatform": "BnF Gallica Digital / Open Library",
        },
        {
            "id": "scrip-1",
            "title": "Surah Al-Jinn (Chapter 72: Verses 1-3)",
            "authorOrSource": "Qur'anic Corpus / Uthmanic Recension",
            "work": "The Holy Qur'an, Mushaf of Medina",
            "yearOrEra": "c. 615-622 CE",
            "pillar": "scriptural",
            "tierLabel": "Tier 1: Canonical Scriptural Codex",
            "stance": "Supports",
            "excerpt": "Say, it has been revealed to me that a group of the jinn listened and said: Indeed, we have heard an astounding Qur'an.",
            "url": "https://quran.com/72/1-3",
            "sourcePlatform": "Quran.com Canonical Database",
        },
        {
            "id": "eso-1",
            "title": "Shams al-Ma'arif wa Lata'if al-'Awarif",
            "authorOrSource": "Ahmad ibn Ali al-Buni",
            "work": "Suleymaniye Library Istanbul MS Ayasofya 2798",
            "yearOrEra": "c. 1225 CE",
            "pillar": "esoteric",
            "tierLabel": "Tier 3: Occult Manuscript & Grimoire Tradition",
            "stance": "Provides Context",
            "excerpt": "Know that the servant spirits of the letters and the seven terrestrial kings are bound by the divine oaths.",
            "url": "https://sacred-texts.com/grim/index.htm",
            "sourcePlatform": "Internet Archive Sacred Texts Corpus",
        },
    ],
    "hermes-trismegistus-emerald-tablet": [
        {
            "id": "acad-herm-1",
            "title": "De Rebus Sacris et Ecclesiasticis Exercitationes XVI",
            "authorOrSource": "Casaubon, Isaac",
            "work": "Officina Nortoniana (London)",
            "yearOrEra": "1614",
            "pillar": "academic",
            "tierLabel": "Tier 1: History of Classical Philology",
            "stance": "Refutes",
            "excerpt": "The language of these Hermetic tracts is saturated with the technical vocabulary of Plato, Aristotle, and Neoplatonists.",
            "url": "https://doi.org/10.1017/CBO9780511707292",
            "sourcePlatform": "Google Books / Cambridge Digital Archive",
        },
        {
            "id": "hist-herm-1",
            "title": "Kitab Sirr al-Khaliqa wa San'at al-Tabi'a",
            "authorOrSource": "Balinas (Pseudo-Apollonius of Tyana)",
            "work": "BnF MS Arabe 2250, fol. 81r",
            "yearOrEra": "c. 750-800 CE",
            "pillar": "historical",
            "tierLabel": "Tier 1: Primary Arabic Treatise",
            "stance": "Supports",
            "excerpt": "Truth, in which there is no doubt! That which is above is from that which is below.",
            "url": "https://gallica.bnf.fr/ark:/12148/btv1b10035882w",
            "sourcePlatform": "Bibliotheque nationale de France (Gallica)",
        },
        {
            "id": "scrip-herm-1",
            "title": "De Civitate Dei (The City of God), Book VIII, Chapter 23",
            "authorOrSource": "Saint Augustine of Hippo",
            "work": "Vatican Latin Codex MS 417",
            "yearOrEra": "426 CE",
            "pillar": "scriptural",
            "tierLabel": "Tier 2: Patristic Christian Critique",
            "stance": "Provides Context",
            "excerpt": "Hermes the Egyptian, who is called Trismegistus, wrote much concerning the gods.",
            "url": "https://www.perseus.tufts.edu/hopper/text?doc=Perseus:text:1999.02.0106",
            "sourcePlatform": "Perseus Digital Library (Tufts University)",
        },
        {
            "id": "eso-herm-1",
            "title": "Newton's Commentary on the Emerald Tablet",
            "authorOrSource": "Newton, Sir Isaac",
            "work": "King's College Cambridge / Keynes MS 28",
            "yearOrEra": "c. 1680-1690",
            "pillar": "esoteric",
            "tierLabel": "Tier 2: Autograph Alchemical Translation",
            "stance": "Supports",
            "excerpt": "That which is below is like that which is above and that which is above is like that which is below.",
            "url": "https://webapp1.dlib.indiana.edu/newton/reference/emerald.do",
            "sourcePlatform": "Cambridge University Digital Library / The Newton Project",
        },
    ],
    "john-dee-enochian-scrying": [
        {
            "id": "acad-dee-1",
            "title": "The Mirror of John Dee: Geochemical Analysis of an Aztec Obsidian Mirror",
            "authorOrSource": "Campbell, Stuart, Healey, Elizabeth, et al.",
            "work": "Antiquity, Vol. 95, Issue 383, pp. 1309-1321",
            "yearOrEra": "2021",
            "pillar": "academic",
            "tierLabel": "Tier 1: Geochemical & Archaeological Analysis",
            "stance": "Supports",
            "excerpt": "Portable X-ray fluorescence analysis demonstrates conclusively that the mirror of John Dee is manufactured from Mexican obsidian from Pachuca.",
            "url": "https://doi.org/10.15184/aqy.2021.132",
            "sourcePlatform": "Cambridge University Press / Antiquity Journal",
        },
        {
            "id": "hist-dee-1",
            "title": "Mysteriorum Liber Primus (The First Book of Mysteries)",
            "authorOrSource": "Dee, Dr. John & Kelley, Edward",
            "work": "British Library Sloane MS 3188, fol. 9r",
            "yearOrEra": "1582-1583",
            "pillar": "historical",
            "tierLabel": "Tier 1: Autograph Manuscript",
            "stance": "Supports",
            "excerpt": "Kelley looked into the stone and saw a little girl clothed in green, saying: I am Madimi.",
            "url": "https://www.bl.uk/collection-items/john-dees-spiritual-diaries",
            "sourcePlatform": "The British Library Digitized Manuscripts",
        },
        {
            "id": "scrip-dee-1",
            "title": "Daemonologie, in Forme of ane Dialogue",
            "authorOrSource": "King James VI of Scotland",
            "work": "Robert Walde-grave (Edinburgh)",
            "yearOrEra": "1597",
            "pillar": "scriptural",
            "tierLabel": "Tier 2: Royal Theological Treatise",
            "stance": "Refutes",
            "excerpt": "They that take upon them to cause spirits to appear in a circle, or in a glass, or in a ring are deceived.",
            "url": "https://archive.org/details/daemonologieinfe00jame",
            "sourcePlatform": "Internet Archive Early English Books Online",
        },
        {
            "id": "eso-dee-1",
            "title": "The Golden Dawn: The Complete Enochian System",
            "authorOrSource": "Mathers, S.L. MacGregor & Westcott, W. Wynn",
            "work": "Private Order Papers / Warburg Institute MS GD 4/12",
            "yearOrEra": "1888-1899",
            "pillar": "esoteric",
            "tierLabel": "Tier 2: Ceremonial Magic Archive",
            "stance": "Supports",
            "excerpt": "The Enochian system is structured around the four Watchtowers and 48 Angelic Calls.",
            "url": "https://sacred-texts.com/oto/index.htm",
            "sourcePlatform": "Sacred Texts Archive",
        },
    ],
}


def _coerce_citation_dict(item: Any) -> Optional[Dict[str, Any]]:
    if item is None:
        return None
    raw = item.model_dump() if hasattr(item, "model_dump") else (dict(item) if isinstance(item, dict) else None)
    if not raw:
        return None
    url = str(raw.get("url") or raw.get("onlineSourceUrl") or raw.get("urlOrArchiveRef") or "").strip()
    if url and not _is_http_url(url):
        url = ""
    return {
        "id": raw.get("id"),
        "title": str(raw.get("title") or "").strip(),
        "authorOrSource": raw.get("authorOrSource"),
        "work": raw.get("work"),
        "yearOrEra": raw.get("yearOrEra"),
        "pillar": raw.get("pillar"),
        "tierLabel": raw.get("tierLabel"),
        "stance": raw.get("stance"),
        "excerpt": raw.get("excerpt") or raw.get("primaryExcerpt"),
        "url": url or None,
        "sourcePlatform": raw.get("sourcePlatform"),
    }


def register_report_citations(
    report_id: str,
    urls: Iterable[str],
    citations: Optional[Iterable[Any]] = None,
    context_summary: Optional[str] = None,
    ttl_seconds: int = DEFAULT_CITATION_TTL_SECONDS,
) -> None:
    """
    Persist verified HTTP(S) citation URLs, full verified citation objects, and authoritative
    context_summary owned by `report_id` into SQLite `report_citations`.
    """
    norm_id = _normalize_report_id(report_id)
    if not norm_id:
        return

    new_urls: List[str] = []
    seen_norm_urls: Set[str] = set()
    for u in (urls or ()):
        if u and _is_http_url(u):
            nu = _normalize_url(u)
            if nu not in seen_norm_urls:
                seen_norm_urls.add(nu)
                new_urls.append(nu)

    new_citations: List[Dict[str, Any]] = []
    for item in (citations or ()):
        coerced = _coerce_citation_dict(item)
        if coerced is None:
            continue
        new_citations.append(coerced)
        c_url = coerced.get("url")
        if c_url and _is_http_url(c_url):
            nu = _normalize_url(c_url)
            if nu not in seen_norm_urls:
                seen_norm_urls.add(nu)
                new_urls.append(nu)

    if not new_urls and not new_citations and context_summary is None:
        return

    existing = storage.report_citations_get(norm_id)
    merged_urls_set: Set[str] = set(existing["urls"] if existing else ())
    merged_urls_set.update(new_urls)

    merged_citations: List[Dict[str, Any]] = list(existing["citations"] if existing else ())
    seen_cit_keys: Set[Tuple[str, str]] = {
        (_normalize_url(str(c.get("url") or "")), str(c.get("title") or "").strip().lower())
        for c in merged_citations
    }
    for c in new_citations:
        ckey = (_normalize_url(str(c.get("url") or "")), str(c.get("title") or "").strip().lower())
        if ckey not in seen_cit_keys:
            seen_cit_keys.add(ckey)
            merged_citations.append(c)

    if context_summary is not None:
        final_summary = context_summary.strip()
    elif existing and existing.get("context_summary"):
        final_summary = existing["context_summary"]
    else:
        final_summary = CURATED_REPORT_CONTEXT_SUMMARIES.get(norm_id, "")

    storage.report_citations_upsert(
        norm_id,
        sorted(merged_urls_set),
        merged_citations,
        final_summary,
        ttl_seconds=ttl_seconds,
    )


def is_citation_url_owned(report_id: Optional[str], url: str) -> bool:
    """
    Verify that `url` is an HTTP(S) URL owned by `report_id` via either
    CURATED_REPORT_URLS or the persistent SQLite citation registry.
    """
    norm_id = _normalize_report_id(report_id)
    if not norm_id or not _is_http_url(url):
        return False
    norm_url = _normalize_url(url)

    curated = CURATED_REPORT_URLS.get(norm_id)
    if curated and norm_url in curated:
        return True

    record = storage.report_citations_get(norm_id)
    if not record:
        return False
    owned_urls = {_normalize_url(u) for u in record.get("urls", []) if u}
    return norm_url in owned_urls


def get_report_verified_citations(report_id: Optional[str]) -> List[Dict[str, Any]]:
    """
    Return authoritative verified citations for `report_id` from curated dossiers
    and/or persistent SQLite report_citations.
    """
    norm_id = _normalize_report_id(report_id)
    if not norm_id:
        return []

    out: List[Dict[str, Any]] = [dict(c) for c in CURATED_REPORT_CITATIONS.get(norm_id, ())]
    seen_keys: Set[Tuple[str, str]] = {
        (_normalize_url(str(c.get("url") or "")), str(c.get("title") or "").strip().lower())
        for c in out
    }

    record = storage.report_citations_get(norm_id)
    if record:
        for c in record.get("citations", []):
            if not isinstance(c, dict):
                continue
            ckey = (_normalize_url(str(c.get("url") or "")), str(c.get("title") or "").strip().lower())
            if ckey not in seen_keys:
                seen_keys.add(ckey)
                out.append(dict(c))
    return out


def get_report_context_summary(report_id: Optional[str]) -> Optional[str]:
    """
    Return server-side authoritative context summary for `report_id` from SQLite
    or pre-seeded curated dossier summaries, or None if not registered.
    """
    norm_id = _normalize_report_id(report_id)
    if not norm_id:
        return None

    record = storage.report_citations_get(norm_id)
    if record and (record.get("context_summary") or "").strip():
        return str(record["context_summary"]).strip()

    curated_summary = CURATED_REPORT_CONTEXT_SUMMARIES.get(norm_id)
    return curated_summary.strip() if curated_summary else None


def clear_citation_registry() -> None:
    """Clear dynamic registered citations in SQLite while preserving curated constants."""
    storage.report_citations_clear()
