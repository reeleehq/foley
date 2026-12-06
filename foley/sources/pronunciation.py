"""The one rule that tells a person saying a word from a sound effect (#295, #328).

Wikimedia Commons and Openverse (its ``wikimedia_audio`` provider) both serve Lingua
Libre's ``LL-Q…`` recordings and files filed under a *pronunciation* category. Each
adapter reads the same ``exclude`` config block and asks :func:`is_pronunciation`, so
the rule cannot drift between them:

* ``pronunciation_title``: a regex searched in the title;
* ``pronunciation_category_words``: words, matched (case-insensitively) inside any
  category name.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Optional


def is_pronunciation(
    rule: Optional[Mapping], *, title: object = "", categories: Iterable = ()
) -> bool:
    """Whether a file with this ``title`` and these ``categories`` is a spoken word.

    Args:
        rule: An adapter's ``exclude`` config block (``None`` or empty: nothing is).
        title: The file's title (anything; read as text).
        categories: Category names (strings, or ``{"title": name}`` mappings as
            MediaWiki returns them).

    >>> rule = {"pronunciation_title": r"^(File:)?LL-Q\\d+ ",
    ...         "pronunciation_category_words": ["pronunciation"]}
    >>> is_pronunciation(rule, title="LL-Q1860 (eng)-Nattes-whoosh.wav")
    True
    >>> is_pronunciation(rule, title="En-us-stumble.ogg",
    ...                  categories=[{"title": "Category:U.S. English pronunciation"}])
    True
    >>> is_pronunciation(rule, title="whoosh.wav", categories=["Whooshes"])
    False
    >>> is_pronunciation(None, title="LL-Q1860 (eng)-x.wav")
    False
    """
    rule = rule or {}
    pattern = rule.get("pronunciation_title")
    if pattern and re.search(pattern, str(title or "")):
        return True
    words = [str(w).lower() for w in rule.get("pronunciation_category_words", ())]
    names = (
        str(c.get("title", "") if isinstance(c, Mapping) else c or "").lower()
        for c in categories or ()
    )
    return any(w in name for name in names for w in words)
