"""Turkish-aware casing and number-to-words helpers.

Python's str.lower()/upper() are not correct for Turkish: "I".lower() must be "ı" and
"i".upper() must be "İ". Always use tr_lower/tr_upper for Turkish text.
"""

from __future__ import annotations

_ONES = ["sıfır", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
_TENS = ["", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"]
_SCALES = [(10**12, "trilyon"), (10**9, "milyar"), (10**6, "milyon"), (1000, "bin")]

# Last word of a cardinal -> ordinal form
_ORDINAL = {
    "sıfır": "sıfırıncı",
    "bir": "birinci",
    "iki": "ikinci",
    "üç": "üçüncü",
    "dört": "dördüncü",
    "beş": "beşinci",
    "altı": "altıncı",
    "yedi": "yedinci",
    "sekiz": "sekizinci",
    "dokuz": "dokuzuncu",
    "on": "onuncu",
    "yirmi": "yirminci",
    "otuz": "otuzuncu",
    "kırk": "kırkıncı",
    "elli": "ellinci",
    "altmış": "altmışıncı",
    "yetmiş": "yetmişinci",
    "seksen": "sekseninci",
    "doksan": "doksanıncı",
    "yüz": "yüzüncü",
    "bin": "bininci",
    "milyon": "milyonuncu",
    "milyar": "milyarıncı",
    "trilyon": "trilyonuncu",
}

MAX_NUMBER = 10**15 - 1


def tr_lower(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def tr_upper(text: str) -> str:
    return text.replace("i", "İ").replace("ı", "I").upper()


def _below_thousand(n: int) -> list[str]:
    words: list[str] = []
    hundreds, rest = divmod(n, 100)
    if hundreds:
        if hundreds > 1:  # "yüz", not "bir yüz"
            words.append(_ONES[hundreds])
        words.append("yüz")
    tens, ones = divmod(rest, 10)
    if tens:
        words.append(_TENS[tens])
    if ones:
        words.append(_ONES[ones])
    return words


def number_to_words(n: int) -> str:
    """Spell out an integer in Turkish. Numbers of 10**15 and above are read digit by digit."""
    if n < 0:
        return "eksi " + number_to_words(-n)
    if n > MAX_NUMBER:
        return " ".join(_ONES[int(d)] for d in str(n))
    if n == 0:
        return _ONES[0]

    words: list[str] = []
    for value, name in _SCALES:
        quotient, n = divmod(n, value)
        if not quotient:
            continue
        if name == "bin" and quotient == 1:  # "bin", not "bir bin"
            words.append("bin")
        else:
            words.extend(_below_thousand(quotient))
            words.append(name)
    if n:
        words.extend(_below_thousand(n))
    return " ".join(words)


def ordinal_to_words(n: int) -> str:
    """Spell out an ordinal: 3 -> 'üçüncü', 21 -> 'yirmi birinci'."""
    cardinal = number_to_words(n)
    if n > MAX_NUMBER or n < 0:
        return cardinal
    head, _, last = cardinal.rpartition(" ")
    ordinal = _ORDINAL.get(last, last)
    return f"{head} {ordinal}".strip()
