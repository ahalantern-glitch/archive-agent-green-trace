"""Arabic orthography folding.

SQLite FTS5's default `unicode61` tokenizer does not fold Arabic letters that
carry the same sound: alef with hamza (أ إ آ ٱ) vs bare alef (ا), ta marbuta (ة)
vs ha (ه), alef maqsura (ى) vs ya (ي). Egyptian everyday spelling uses the bare
forms, so an index built from canonical text misses the same word written the
common way. This module folds both sides to a single form.
"""
import re, unicodedata

_TATWEEL = "\u0640"
_DIACRITICS = re.compile("[\u064B-\u0652\u0670\u0653-\u0655\u06D6-\u06ED]")
_ALEF = {"\u0623": "\u0627", "\u0625": "\u0627", "\u0622": "\u0627", "\u0671": "\u0627"}

def fold_ar(text):
    if not isinstance(text, str):
        return text
    s = unicodedata.normalize("NFC", text)
    s = _DIACRITICS.sub("", s.replace(_TATWEEL, ""))
    s = "".join(_ALEF.get(ch, ch) for ch in s)
    s = s.replace("\u0629", "\u0647")   # ة -> ه
    s = s.replace("\u0649", "\u064A")   # ى -> ي
    s = s.replace("\u0624", "\u0648")   # ؤ -> و
    s = s.replace("\u0626", "\u064A")   # ئ -> ي
    return s
