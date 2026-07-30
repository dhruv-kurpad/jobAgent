_TITLE_WEIGHT = 0.3
_SENIORITY_WEIGHT = 0.2
_INCLUDE_WEIGHT = 0.3
_EXCLUDE_WEIGHT = 0.2

DEFAULT_MATCH_THRESHOLD = 0.5


def compute_match_score(title: str, description: str, preferences: dict) -> float:
    """Weighted field overlap against profiles.preferences (specs/search.md
    'Match score (resolved)'). Four independent checks, each contributing a
    fixed weight when satisfied, summed and clamped to [0, 1]. Deliberately
    excludes location/remote matching. An empty preference list for a given
    check is treated as trivially satisfied (nothing configured to violate),
    so an unconfigured profile matches broadly rather than never matching."""
    title_lower = title.lower()
    text_lower = f"{title} {description}".lower()

    titles = [t.lower() for t in preferences.get("titles", [])]
    title_hit = not titles or any(t in title_lower for t in titles)

    seniority = [s.lower() for s in preferences.get("seniority", [])]
    seniority_hit = not seniority or any(s in title_lower for s in seniority)

    keywords_include = [k.lower() for k in preferences.get("keywords_include", [])]
    include_hit = not keywords_include or any(k in text_lower for k in keywords_include)

    keywords_exclude = [k.lower() for k in preferences.get("keywords_exclude", [])]
    exclude_hit = not any(k in text_lower for k in keywords_exclude)

    score = (
        (_TITLE_WEIGHT if title_hit else 0.0)
        + (_SENIORITY_WEIGHT if seniority_hit else 0.0)
        + (_INCLUDE_WEIGHT if include_hit else 0.0)
        + (_EXCLUDE_WEIGHT if exclude_hit else 0.0)
    )
    return max(0.0, min(1.0, score))
