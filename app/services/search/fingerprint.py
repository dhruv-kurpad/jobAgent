import hashlib
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TRACKING_PREFIXES = ("utm_",)
_TRACKING_PARAMS = {"gclid", "fbclid", "ref", "mc_cid", "mc_eid"}


def strip_tracking_params(url: str) -> str:
    parts = urlsplit(url)
    kept = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith(_TRACKING_PREFIXES) and k.lower() not in _TRACKING_PARAMS
    ]
    query = urlencode(kept)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))


def compute_fingerprint(source: str, company: str, title: str, url_component: str) -> str:
    """Normative algorithm (spec.md §6.2): sha256 of lower/trimmed
    source|company|title|url_without_tracking_params. `url_component` is
    normally the posting URL; per spec.md an adapter may substitute
    `external_id` here when a source's URL is missing/unstable (harmless to run
    through strip_tracking_params — external ids have no query string)."""
    cleaned = strip_tracking_params(url_component)
    normalized = "|".join(part.strip().lower() for part in (source, company, title, cleaned))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
