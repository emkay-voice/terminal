"""The terminal's words in every Emkay language (locale/<lang>.json).

Command names stay English, as in Linux and OpenVoiceOS; what the terminal
says about them – help, errors, the welcome – is in the user's language.
"""
import json
from functools import lru_cache
from pathlib import Path

LOCALE = Path(__file__).parent / "locale"


@lru_cache(maxsize=None)
def _load(code: str) -> dict:
    f = LOCALE / f"{code}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def codes(lang: str) -> list:
    """The files to look in for `lang`, best first: da-DK → da, en."""
    lang = (lang or "en").replace("_", "-").lower()
    out = []
    if lang in ("pt-br", "pt-pt"):
        out.append("pt-BR" if lang == "pt-br" else "pt")
    base = lang.split("-")[0]
    if base == "no":
        base = "nb"
    out += [base, "en"]
    return list(dict.fromkeys(out))


class Texts:
    def __init__(self, lang: str = "en"):
        self.lang = lang

    def __call__(self, _key: str, **values) -> str:
        # _key, so a text may have a {key} of its own
        for code in codes(self.lang):
            text = _load(code).get(_key)
            if text is not None:
                break
        else:
            text = _key
        try:
            return text.format(**values)
        except (KeyError, IndexError, ValueError):
            return text

    def has(self, key: str) -> bool:
        return any(key in _load(c) for c in codes(self.lang))
