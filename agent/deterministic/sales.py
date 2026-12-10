"""Conservative counter-evidence checks for customer-authored sales quotes."""
import re

_TOPICS = {
    "new_car": re.compile(r"new[ -]+(?:car|vehicle)|buy\w*\s+(?:a\s+)?car|nay[ai]\s+(?:car|gaadi)|नई\s+(?:कार|गाड़ी)|on[- ]road|\bautomatic\b|(?:\d+|five|six|seven|eight)[- ]?seater", re.I),
    "exchange": re.compile(r"exchange|trade[ -]?in|resale|replace\s+(?:my|our|the)\s+(?:car|vehicle)|(?:existing|current|old|purani)\s+(?:car|vehicle|gaadi)|\bbadal\w*|एक्सचेंज|बदल|पुरानी\s+गाड़ी", re.I),
    "accessories": re.compile(r"accessor|dash\s*cam|seat\s*cover|alloy|floor\s*mat|reverse\s*camera|music\s*system|stereo|एक्सेसरी|सीट\s*कवर|कैमरा|म्यू[ज़ज]+िक|स्टीरियो", re.I),
    "extended_warranty": re.compile(r"(?:extended|extend|extra|additional)\s+warranty|warranty\s+(?:extend|extension|option)|वारंटी|warranty", re.I),
}
_NEGATION = re.compile(r"\b(?:(?:not|never)\s+(?:want|need|buy|buying|looking|interested|considering)|(?:don't|dont|do\s+not)\s+(?:want|need|buy|send)|no\s+interest|nahi|nahin|mat)\b|नहीं|नही|(?<![\w\u0900-\u097f])मत(?![\w\u0900-\u097f])", re.I)


def sales_quote_is_active(thread, evidence, interest):
    """A real substring alone cannot prove that its topic was requested positively.

    Existing later-turn withdrawal handling remains in SlotGuard. This check catches
    wrong-topic and same-clause negation, including a quote that omits its negation.
    Unknown phrasing is left for advisor clarification rather than invented proof.
    """
    msg = next((m for m in thread.messages if m.id == evidence.msg_id and m.sender == "customer"), None)
    if msg is None or interest not in _TOPICS:
        return False
    offset = evidence.char_start or 0
    quote_end = evidence.char_end or offset + len(evidence.exact_quote or "")
    parts = [p for p in re.finditer(r"[^.!?;\n]+", msg.text) if p.start() < quote_end and p.end() > offset]
    for part in parts[:1]:
        if part.start() <= offset < part.end():
            clause = msg.text[part.start():parts[-1].end()]
            # Contrast clauses can renew interest after an unrelated refusal.
            segments = re.split(r"\bbut\b|\blekin\b|लेकिन", clause, flags=re.I)
            local_offset = offset - part.start()
            chosen = clause
            if len(segments) > 1:
                for segment in segments:
                    start = clause.find(segment)
                    if start <= local_offset < start + len(segment):
                        chosen = segment
                        break
            return bool(_TOPICS[interest].search(chosen) and not _NEGATION.search(chosen))
    return False
