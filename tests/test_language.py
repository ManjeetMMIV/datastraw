import pytest

from aria.language import detect, reply_language


@pytest.mark.parametrize("text, expected", [
    ("Hi, where is my order? The order ID is O R D one zero one.", "English"),
    ("What is your return policy?", "English"),
    ("ORD 103 hai, phone 1177", "Hinglish"),
    ("Mujhe apna order cancel karna hai", "Hinglish"),
    ("अच्छा, मुझे एक और ऑर्डर कैंसल करना है", "Hinglish"),
    ("मेरा सामान कहाँ है?", "Hindi"),
    ("Can you do it? It is the main thing for me to do.", "English"),   # "main", "me", "do" are English here
    ("O R D one zero three, one one seven seven", None),
    ("Okay", None), ("Yes, please", None), ("1177", None), ("", None),
])
def test_detect(text, expected):
    assert detect(text) == expected


def test_newest_clear_sentence_decides():
    assert reply_language("Auto-detect", ["Where is my parcel?", "Mera order cancel karo", "1177"]) == "Hinglish"
    assert reply_language("Auto-detect", ["Mera order kahan hai", "What is your return policy?"]) == "English"
    assert reply_language("Auto-detect", ["okay"]) is None


def test_the_panel_setting_wins():
    assert reply_language("Hindi", ["Where is my parcel?"]) == "Hindi"
