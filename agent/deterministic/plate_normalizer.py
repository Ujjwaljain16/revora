"""Multilingual spoken-plate & alphanumeric Indian vehicle registration normalizer.

Produces plausible normalized registration candidates (e.g. KA05MN8565) with original
character spans across:
- Standard/spaced/hyphenated alphanumeric plates (KA 05 MH 1234, TS09-EK-4471)
- English letter names (kay ay, ex wai, em see, double u)
- Devanagari letter transliterations (के ए, एम एच, एस आर, ज़ीरो, फाइव)
- English & Hindi/Hinglish digit/number words (0-99, grouped two-digit pairs, double-X)

Never uses dev-specific lookup tables; candidates are verified syntactically and later
validated against trusted /customer_lookup results.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from agent.models import MessageInput, PlateCandidate

INDIAN_STATE_CODES = frozenset(
    {
        "AP", "AR", "AS", "BR", "CG", "CH", "DD", "DL", "DN", "GA", "GJ",
        "HP", "HR", "JH", "JK", "KA", "KL", "LA", "LD", "MH", "ML", "MN",
        "MP", "MZ", "NL", "OD", "OR", "PB", "PY", "RJ", "SK", "TN", "TR",
        "TS", "UK", "UP", "WB",
    }
)

# Letter phonetics -> list of plausible ASCII letters (primary first)
_LETTER_PHONETICS: dict[str, list[str]] = {
    # English letter names & Romanized Hindi variants
    "a": ["A"], "ay": ["A"], "eh": ["A"], "ae": ["A"],
    "b": ["B"], "bee": ["B"], "bi": ["B"],
    "c": ["C"], "see": ["C"], "cee": ["C"], "si": ["C"],
    "d": ["D"], "dee": ["D"], "di": ["D"],
    "e": ["E"], "ee": ["E"],
    "f": ["F"], "ef": ["F"], "eff": ["F"],
    "g": ["G"], "jee": ["G", "J"], "ji": ["G", "J"], "gee": ["G"],
    "h": ["H"], "aitch": ["H"], "ech": ["H"], "aich": ["H"],
    "i": ["I"], "eye": ["I"], "ai": ["I"],
    "j": ["J"], "jay": ["J"], "je": ["J"],
    "k": ["K"], "kay": ["K"], "ke": ["K"],
    "l": ["L"], "el": ["L"], "ell": ["L"],
    "m": ["M"], "em": ["M"],
    "n": ["N"], "en": ["N"],
    "o": ["O"], "oh": ["O"],
    "p": ["P"], "pee": ["P"], "pi": ["P"],
    "q": ["Q"], "cue": ["Q"], "kyu": ["Q"], "kew": ["Q"],
    "r": ["R"], "aar": ["R"], "ar": ["R"], "are": ["R"],
    "s": ["S"], "es": ["S"], "ess": ["S"],
    "t": ["T"], "tee": ["T"], "ti": ["T"],
    "u": ["U"], "you": ["U"], "yu": ["U"],
    "v": ["V"], "vee": ["V"], "vi": ["V"], "vhee": ["V"],
    "w": ["W"], "doubleu": ["W"], "dublu": ["W"],
    "x": ["X"], "ex": ["X"],
    "y": ["Y"], "wai": ["Y"], "why": ["Y"], "wy": ["Y"],
    "z": ["Z"], "zed": ["Z"], "zee": ["Z"],
    # Devanagari letter transliterations
    "के": ["K"], "ए": ["A"], "ऐ": ["A"],
    "बी": ["B"], "सी": ["C"], "डी": ["D"],
    "ई": ["E"], "एफ": ["F"], "एफ़": ["F"],
    "जी": ["G", "J"], "एच": ["H"], "आई": ["I"],
    "जे": ["J"], "एल": ["L"], "एम": ["M"],
    "एन": ["N"], "ओ": ["O"], "पी": ["P"],
    "क्यू": ["Q"], "आर": ["R"], "एस": ["S"],
    "टी": ["T"], "यू": ["U"], "वी": ["V"], "व्ही": ["V"],
    "डब्ल्यू": ["W"], "डब्लू": ["W"], "एक्स": ["X"],
    "वाई": ["Y"], "वाय": ["Y"], "ज़ेड": ["Z"], "जेड": ["Z"], "ज़ी": ["Z"],
}

_TWO_TOKEN_LETTER: dict[tuple[str, str], list[str]] = {
    ("double", "u"): ["W"],
    ("डबल", "यू"): ["W"],
}

# English + Hinglish + Devanagari numbers (0..99)
_SINGLE_DIGIT_WORDS: dict[str, str] = {
    "0": "0", "zero": "0", "ज़ीरो": "0", "जिरो": "0", "शून्य": "0", "shunya": "0", "sifr": "0",
    "1": "1", "one": "1", "वन": "1", "एक": "1", "ek": "1",
    "2": "2", "two": "2", "टू": "2", "दो": "2", "do": "2",
    "3": "3", "three": "3", "थ्री": "3", "तीन": "3", "teen": "3",
    "4": "4", "four": "4", "फोर": "4", "चार": "4", "char": "4", "chaar": "4",
    "5": "5", "five": "5", "फाइव": "5", "पाँच": "5", "पांच": "5", "paanch": "5", "panch": "5",
    "6": "6", "six": "6", "सिक्स": "6", "छह": "6", "छे": "6", "chhah": "6", "chhe": "6",
    "7": "7", "seven": "7", "सेवन": "7", "सात": "7", "saat": "7",
    "8": "8", "eight": "8", "एट": "8", "एठ": "8", "आठ": "8", "aath": "8",
    "9": "9", "nine": "9", "नाइन": "9", "नौ": "9", "nau": "9",
}

_TWO_DIGIT_WORDS: dict[str, str] = {
    # English 10-99 (common + tens)
    "ten": "10", "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14",
    "fifteen": "15", "sixteen": "16", "seventeen": "17", "eighteen": "18", "nineteen": "19",
    "twenty": "20", "thirty": "30", "forty": "40", "fifty": "50",
    "sixty": "60", "seventy": "70", "eighty": "80", "ninety": "90",
    # Devanagari English loanwords
    "टेन": "10", "इलेवन": "11", "ट्वेल्व": "12", "थर्टीन": "13", "फोर्टीन": "14",
    "फिफ्टीन": "15", "सिक्सटीन": "16", "सेवंटीन": "17", "एटीन": "18", "नाइन्टीन": "19",
    "ट्वेंटी": "20", "थर्टी": "30", "फोर्टी": "40", "फिफ्टी": "50",
    "सिक्स्टी": "60", "सेवंटी": "70", "एटी": "80", "नाइंटी": "90",
    # Hindi 10..99 (Devanagari + Romanized Hinglish)
    "दस": "10", "das": "10",
    "ग्यारह": "11", "gyarah": "11",
    "बारह": "12", "barah": "12",
    "तेरह": "13", "terah": "13",
    "चौदह": "14", "chaudah": "14",
    "पंद्रह": "15", "pandrah": "15",
    "सोलह": "16", "solah": "16",
    "सत्रह": "17", "satrah": "17",
    "अठारह": "18", "atharah": "18", "अट्ठारह": "18",
    "उन्नीस": "19", "unnis": "19",
    "बीस": "20", "bees": "20",
    "इक्कीस": "21", "ikkees": "21", "ikkis": "21",
    "बाईस": "22", "baees": "22", "bais": "22",
    "तेईस": "23", "tees_23": "23", "teis": "23",
    "चौबीस": "24", "chaubis": "24",
    "पच्चीस": "25", "pachchees": "25", "pachis": "25",
    "छब्बीस": "26", "chhabbees": "26", "chhabbis": "26",
    "सत्ताईस": "27", "sattais": "27",
    "अट्ठाईस": "28", "अठाईस": "28", "atthais": "28",
    "उनतीस": "29", "untees": "29",
    "तीस": "30", "tees": "30",
    "इकतीस": "31", "iktees": "31",
    "बत्तीस": "32", "battees": "32",
    "तैंतीस": "33", "taintees": "33",
    "चौंतीस": "34", "chauntees": "34",
    "पैंतीस": "35", "paintees": "35",
    "छत्तीस": "36", "chhattees": "36",
    "सैंतीस": "37", "saintees": "37",
    "अड़तीस": "38", "adtees": "38",
    "उनतालीस": "39", "untalis": "39",
    "चालीस": "40", "chalis": "40",
    "इकतालीस": "41", "iktalis": "41",
    "बयालीस": "42", "bayalis": "42",
    "तैंतालीस": "43", "taintalis": "43",
    "चवालीस": "44", "chawalis": "44",
    "पैंतालीस": "45", "paintalis": "45",
    "छियालीस": "46", "chhiyalis": "46",
    "सैंतालीस": "47", "saintalis": "47",
    "अड़तालीस": "48", "adtalis": "48",
    "उनचास": "49", "unchas": "49",
    "पचास": "50", "pachas": "50",
    "इक्यावन": "51", "ikyawan": "51",
    "बावन": "52", "bawan": "52",
    "तिरपन": "53", "tirpan": "53",
    "चौवन": "54", "chauwan": "54",
    "पचपन": "55", "pachpan": "55",
    "छप्पन": "56", "chhappan": "56",
    "सत्तावन": "57", "sattawan": "57",
    "अट्ठावन": "58", "atthawan": "58",
    "उनसठ": "59", "unsath": "59",
    "साठ": "60", "saath": "60",
    "इकसठ": "61", "iksath": "61",
    "बासठ": "62", "basath": "62",
    "तिरसठ": "63", "tirsath": "63",
    "चौंसठ": "64", "chaunsath": "64",
    "पैंसठ": "65", "painsath": "65",
    "छियासठ": "66", "chhiyasath": "66",
    "सरसठ": "67", "sarsath": "67",
    "अड़सठ": "68", "adsath": "68",
    "उनहत्तर": "69", "unhattar": "69",
    "सत्तर": "70", "sattar": "70",
    "इकहत्तर": "71", "ikhattar": "71",
    "बहत्तर": "72", "bahattar": "72",
    "तिहत्तर": "73", "tihattar": "73",
    "चौहत्तर": "74", "chauhattar": "74",
    "पचहत्तर": "75", "pachhattar": "75",
    "छिहत्तर": "76", "chhihattar": "76",
    "सतहत्तर": "77", "sathattar": "77",
    "अठहत्तर": "78", "athhattar": "78",
    "उनासी": "79", "unasi": "79",
    "अस्सी": "80", "assi": "80",
    "इक्यासी": "81", "ikyasi": "81",
    "बयासी": "82", "bayasi": "82",
    "तिरासी": "83", "tirasi": "83",
    "चौरासी": "84", "chaurasi": "84",
    "पचासी": "85", "pachasi": "85",
    "छियासी": "86", "chhiyasi": "86",
    "सत्तासी": "87", "sattasi": "87",
    "अठासी": "88", "athasi": "88",
    "नवासी": "89", "nawasi": "89",
    "नब्बे": "90", "nabbe": "90",
    "इक्यानवे": "91", "ikyanwe": "91",
    "बानवे": "92", "banwe": "92",
    "तिरानवे": "93", "tiranwe": "93",
    "चौरानवे": "94", "chauranwe": "94",
    "पचानवे": "95", "pachanwe": "95",
    "छियानवे": "96", "chhiyanwe": "96",
    "सत्तानवे": "97", "sattanwe": "97",
    "अट्ठानवे": "98", "atthanwe": "98",
    "निन्यानवे": "99", "ninyanwe": "99",
}

_ENGLISH_TENS: dict[str, int] = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
    "ट्वेंटी": 20, "थर्टी": 30, "फोर्टी": 40, "फिफ्टी": 50,
    "सिक्स्टी": 60, "सेवंटी": 70, "एटी": 80, "नाइंटी": 90,
}

_ENGLISH_UNITS: dict[str, int] = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "वन": 1, "टू": 2, "थ्री": 3, "फोर": 4, "फाइव": 5,
    "सिक्स": 6, "सेवन": 7, "एट": 8, "नाइन": 9,
}

_DOUBLE_WORDS = frozenset({"double", "डबल"})
_STANDARD_PLATE_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z]{2})[\s\-]*([0-9]{2})[\s\-]*([A-Za-z]{1,2})[\s\-]*([0-9]{4})(?![A-Za-z0-9])"
)
_TOKEN_RE = re.compile(r"[A-Za-z0-9]+|[\u0900-\u097F]+")


@dataclass(frozen=True)
class _Tok:
    text: str
    low: str
    start: int
    end: int


def _tokenize(text: str) -> list[_Tok]:
    return [
        _Tok(text=m.group(0), low=m.group(0).lower(), start=m.start(), end=m.end())
        for m in _TOKEN_RE.finditer(text)
    ]


def _consume_letters(tokens: list[_Tok], idx: int, target_count: int) -> list[tuple[str, int]]:
    """Consume `target_count` spoken/written letters starting at `idx`.

    Returns list of (letters_str, next_idx).
    """
    if target_count == 0:
        return [("", idx)]
    if idx >= len(tokens):
        return []

    tok = tokens[idx]
    results: list[tuple[str, int]] = []

    # Case 1: two-letter/multi-letter raw ASCII chunk like "KA" or "MN"
    if tok.text.isascii() and tok.text.isalpha() and len(tok.text) == target_count:
        # Guard: avoid treating random English words as letters unless uppercase or phonetic match
        if tok.text.isupper() or tok.low in _LETTER_PHONETICS or len(tok.text) <= 2:
            results.append((tok.text.upper(), idx + 1))

    # Case 2: two-token phonetic like "double u"
    if idx + 1 < len(tokens):
        pair = (tok.low, tokens[idx + 1].low)
        if pair in _TWO_TOKEN_LETTER:
            for ch in _TWO_TOKEN_LETTER[pair]:
                for rest, nxt in _consume_letters(tokens, idx + 2, target_count - 1):
                    results.append((ch + rest, nxt))

    # Case 3: single phonetic token (English letter name or Devanagari)
    if tok.low in _LETTER_PHONETICS:
        for ch in _LETTER_PHONETICS[tok.low]:
            for rest, nxt in _consume_letters(tokens, idx + 1, target_count - 1):
                if (ch + rest, nxt) not in results:
                    results.append((ch + rest, nxt))

    return results


def _consume_digits(tokens: list[_Tok], idx: int, needed: int) -> list[tuple[str, int]]:
    """Consume `needed` digits starting at `idx` using single digits, 2-digit numbers, or 'double X'."""
    if needed == 0:
        return [("", idx)]
    if idx >= len(tokens):
        return []

    tok = tokens[idx]
    results: list[tuple[str, int]] = []

    # Raw numeric token (e.g. "05", "4411")
    if tok.text.isascii() and tok.text.isdigit() and len(tok.text) <= needed:
        for rest, nxt in _consume_digits(tokens, idx + 1, needed - len(tok.text)):
            results.append((tok.text + rest, nxt))

    # "double <digit>" -> 2 identical digits
    if needed >= 2 and tok.low in _DOUBLE_WORDS and idx + 1 < len(tokens):
        nxt_tok = tokens[idx + 1]
        if nxt_tok.low in _SINGLE_DIGIT_WORDS:
            d = _SINGLE_DIGIT_WORDS[nxt_tok.low]
            for rest, nxt in _consume_digits(tokens, idx + 2, needed - 2):
                results.append((d + d + rest, nxt))

    # Compound English tens + unit (e.g. "eighty five")
    if needed >= 2 and tok.low in _ENGLISH_TENS and idx + 1 < len(tokens):
        u_tok = tokens[idx + 1]
        if u_tok.low in _ENGLISH_UNITS:
            val = str(_ENGLISH_TENS[tok.low] + _ENGLISH_UNITS[u_tok.low])
            for rest, nxt in _consume_digits(tokens, idx + 2, needed - 2):
                results.append((val + rest, nxt))

    # Single digit word ("zero", "five", "पाँच")
    if tok.low in _SINGLE_DIGIT_WORDS:
        d = _SINGLE_DIGIT_WORDS[tok.low]
        for rest, nxt in _consume_digits(tokens, idx + 1, needed - 1):
            results.append((d + rest, nxt))

    # Two-digit word ("twelve", "पचासी", "solah", "twenty")
    if needed >= 2 and tok.low in _TWO_DIGIT_WORDS:
        d2 = _TWO_DIGIT_WORDS[tok.low]
        for rest, nxt in _consume_digits(tokens, idx + 1, needed - 2):
            results.append((d2 + rest, nxt))

    return results


def extract_plate_candidates(messages: Iterable[MessageInput]) -> list[PlateCandidate]:
    """Extract alphanumeric and spoken-plate registration candidates with source spans."""
    candidates: list[PlateCandidate] = []
    seen: set[tuple[str, str, int]] = set()

    for msg in messages:
        text = msg.text

        # Pass 1: Explicit standard alphanumeric plates (high confidence)
        for m in _STANDARD_PLATE_RE.finditer(text):
            state = m.group(1).upper()
            rto = m.group(2)
            series = m.group(3).upper()
            num = m.group(4)
            if state not in INDIAN_STATE_CODES:
                continue
            reg = f"{state}{rto}{series}{num}"
            key = (reg, msg.id, m.start())
            if key not in seen:
                seen.add(key)
                candidates.append(
                    PlateCandidate(
                        reg_number=reg,
                        msg_id=msg.id,
                        char_start=m.start(),
                        char_end=m.end(),
                        source_span=m.group(0),
                        confidence="high",
                        rule_id="PLATE_ALPHANUM_REGEX",
                    )
                )

        # Pass 2: Spoken / phonetic plate sequence parser
        tokens = _tokenize(text)
        for i in range(len(tokens)):
            # Skip single ambiguous lowercase English words like "ka" unless followed by digits
            state_opts = _consume_letters(tokens, i, 2)
            for state, idx_after_state in state_opts:
                if state not in INDIAN_STATE_CODES:
                    continue
                # Guard against Hinglish postposition "ka" unless uppercase or Devanagari or followed by digit
                if tokens[i].text.isascii() and tokens[i].text.islower() and tokens[i].low == "ka":
                    if idx_after_state >= len(tokens) or not (
                        tokens[idx_after_state].low in _SINGLE_DIGIT_WORDS
                        or tokens[idx_after_state].low in _TWO_DIGIT_WORDS
                        or tokens[idx_after_state].text.isdigit()
                    ):
                        continue

                rto_opts = _consume_digits(tokens, idx_after_state, 2)
                for rto, idx_after_rto in rto_opts:
                    for series_len in (2, 1):
                        series_opts = _consume_letters(tokens, idx_after_rto, series_len)
                        for series, idx_after_series in series_opts:
                            num_opts = _consume_digits(tokens, idx_after_series, 4)
                            for num, idx_end in num_opts:
                                reg = f"{state}{rto}{series}{num}"
                                span_start = tokens[i].start
                                span_end = tokens[idx_end - 1].end
                                key = (reg, msg.id, span_start)
                                if key not in seen:
                                    seen.add(key)
                                    conf = "medium" if idx_end - i >= 4 else "high"
                                    candidates.append(
                                        PlateCandidate(
                                            reg_number=reg,
                                            msg_id=msg.id,
                                            char_start=span_start,
                                            char_end=span_end,
                                            source_span=text[span_start:span_end],
                                            confidence=conf,
                                            rule_id="PLATE_SPOKEN_PHONETIC",
                                        )
                                    )

    return candidates
