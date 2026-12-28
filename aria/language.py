"""Which language is the customer speaking? Decided in code, because the model kept drifting back into English."""
import re

# Hindi words in Roman letters that are not also English words (so no "main", "me", "to" or "do").
HINDI = set("""aap aapka aapki aapko abhi accha achha aur batao bataiye bhi bilkul chahiye dijiye gaya gayi haan hai hain hoon hua hui
ji kab kahan kaise kar karke karna karo kardo karti sakti ka ki ko koi kya kyun kitna kitne mera mere meri mujhe nahi nahin raha
rahi se theek toota wala wapas yeh""".split())
# English words that Hindi speakers use every day, as the transcriber writes them in Devanagari.
LOANWORDS = re.compile("ऑर्डर|कैंसल|फोन|फ़ोन|नंबर|डिजिट|लास्ट|आईडी|रिटर्न|रिफंड|प्रोडक्ट|डिलीवरी|प्लीज|ओके")
# Words that say nothing about the language: greetings, numbers and order vocabulary.
NEUTRAL = set("""a b c d hi hello hey ok okay yes no yeah please thanks thank you ord order id dash number phone digits
last cancel zero one two three four five six seven eight nine o r""".split())


def detect(text: str) -> str | None:
    """English, Hindi or Hinglish. None when the sentence gives no clue, such as 'okay' or an order ID."""
    latin = re.findall(r"[a-z]+", text.lower())
    if re.search("[\u0900-\u097f]", text):
        return "Hinglish" if latin or LOANWORDS.search(text) else "Hindi"
    if any(word in HINDI for word in latin):
        return "Hinglish"
    return "English" if sum(word not in NEUTRAL for word in latin) >= 2 else None


def reply_language(setting: str, customer_lines: list[str]) -> str | None:
    """The panel's choice wins. On Auto-detect, the newest sentence that gives a clue decides."""
    if setting != "Auto-detect":
        return setting
    return next((found for line in reversed(customer_lines) if (found := detect(line))), None)
