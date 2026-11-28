"""
Emergency word check. In the final project this runs on every caller sentence
before the AI answers; here staff can try it on the Suggest department screen.
"""

EMERGENCY_WORDS = [
    "chest pain", "can't breathe", "cannot breathe", "breathing difficulty",
    "unconscious", "fainted", "heavy bleeding", "stroke", "accident", "poison", "suicide",
    "നെഞ്ചുവേദന", "ശ്വാസം കിട്ടുന്നില്ല", "ബോധം പോയി", "അപകടം",
]


def is_emergency(text):
    text = text.lower()
    return any(word in text for word in EMERGENCY_WORDS)