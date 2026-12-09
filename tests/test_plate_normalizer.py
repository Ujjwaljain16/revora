"""Tests for multilingual spoken-plate and alphanumeric normalizer."""
import pytest

from agent.deterministic.plate_normalizer import extract_plate_candidates
from agent.models import MessageInput


def _msg(text: str, msg_type: str = "text") -> MessageInput:
    return MessageInput(
        id="m1",
        channel="whatsapp",
        sender="customer",
        phone="+919800000001",
        ts="2027-01-12T10:00:00+05:30",
        type=msg_type,  # type: ignore[arg-type]
        text=text,
    )


@pytest.mark.parametrize(
    ("text", "expected_reg"),
    [
        ("My car is KA 05 MH 1234", "KA05MH1234"),
        ("Booking for ts-09-ek-4471 tomorrow", "TS09EK4471"),
        ("Plate DL01C9988 needs alignment", "DL01C9988"),
        ("Mera number kay ay zero five em en eight five six five hai", "KA05MN8565"),
        ("Car is em aich twelve ay ar double four double one", "MH12AR4411"),
        ("के ए ज़ीरो फाइव एम एन पचासी पैंसठ", "KA05MN8565"),
        ("एम एच बारह एच आर अट्ठाईस सोलह", "MH12HR2816"),
        ("के ए ज़ीरो थ्री जे ई फोर वन सेवन सिक्स", "KA03JE4176"),
        ("एम एच वन टू जेड यू सेवन एट टू वन", "MH12ZU7821"),
        ("double u bee zero two ay bee nineteen twenty", "WB02AB1920"),
    ],
)
def test_extracts_valid_plates(text: str, expected_reg: str):
    cands = extract_plate_candidates([_msg(text, "voice_note_transcript")])
    regs = {c.reg_number for c in cands}
    assert expected_reg in regs
    for c in cands:
        assert c.msg_id == "m1"
        assert 0 <= c.char_start < c.char_end <= len(text)
        assert c.source_span == text[c.char_start : c.char_end]


def test_phonetic_ambiguity_preserves_plausible_candidates():
    # "जी" in speech-to-text can correspond to 'G' or 'J'
    cands = extract_plate_candidates([_msg("के ए ज़ीरो थ्री जी ई चार एक सात छह", "voice_note_transcript")])
    regs = {c.reg_number for c in cands}
    assert "KA03GE4176" in regs
    assert "KA03JE4176" in regs


@pytest.mark.parametrize(
    "noise_text",
    [
        "gaadi ka number kya hai",
        "ZZ99AA1234 invalid state code",
        "kal 10 baje aana hai 2027",
        "mera bill 8565 rupaye hai",
        "KA 05 incomplete",
    ],
)
def test_ignores_noise_and_invalid_plates(noise_text: str):
    cands = extract_plate_candidates([_msg(noise_text)])
    assert cands == []
