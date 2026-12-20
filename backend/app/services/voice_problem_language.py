"""Conservative language cues shared by voice extraction and guidance.

These cues describe reported symptoms, not verified diagnostic findings.
"""
import re


def problem_text(text: str) -> str:
    """Mask explicit denials of faults without masking symptoms like 'not working'."""
    text = text.replace("’", "'").replace("‘", "'")
    # 'Not failing' denies a fault; 'not starting' describes one.
    patterns = (
        r"\b(?:not|never|isn't|aren't|wasn't|weren't|doesn't|don't|didn't)\s+"
        r"(?:currently\s+)?(?:fail(?:s|ed|ing)?|crash(?:es|ed|ing)?|broken|"
        r"having\s+(?:(?:any|an?)\s+)?(?:problems?|issues?|errors?|faults?)|"
        r"(?:get(?:ting)?|see(?:ing)?|show(?:ing)?)\s+(?:(?:any|an?)\s+)?(?:errors?|problems?|issues?))\b",
        r"\b(?:no|without|free of)\s+(?:known\s+|any\s+)?(?:errors?|problems?|issues?|faults?|crashes|failures?)\b",
        r"\b(?:not|never|isn't|aren't|wasn't|weren't)\s+(?:very\s+|an?\s+)?"
        r"(?:high|excessive|heavy|slow|sluggish|frozen|unresponsive|problem|issue|fault|concern|warning)\b",
        r"\bno\s+(?:known\s+|any\s+)?warnings?\b",
        r"\b(?:(?:do|does|did)\s+not|don't|doesn't|didn't)\s+(?:have|experience|see|get)\s+"
        r"(?:(?:any|an?)\s+)?(?:errors?|problems?|issues?|faults?)\b",
    )
    for pattern in patterns:
        text = re.sub(pattern, " ", text, flags=re.I)
    return text


def informational_question(text: str) -> bool:
    """Exclude requests for definitions or general instructions, not repair requests."""
    text = text.replace("’", "'").strip()
    if re.match(r"(?:what is wrong with|what is the fix for|what can i do (?:about|when))\b", text, re.I):
        return False
    if re.search(r"\b(?:how (?:can|do|should|to|could)\b[^.!?;]{0,65}\b(?:fix|resolve|repair|troubleshoot|diagnose)|"
                 r"(?:help me|please) (?:fix|resolve|repair|troubleshoot|diagnose))\b", text, re.I):
        return False
    return bool(re.match(
        r"(?:what (?:is|are|does|do|happens|happened|means?)\b|"
        r"how (?:does|do|is|can i (?:check|find|install)|to (?:check|find|install))\b|"
        r"(?:tell me about|explain|define|(?:can|could) you (?:explain|tell me what))\b|"
        r"(?:is|are|was|were|does|do|did)\b)", text, re.I))


# Contrast clauses keep successful checks from becoming evidence of a fault.
# Split conjunctions only at word boundaries; a missing subject can be supplied
# by the surrounding application context.
def symptom_clauses(text: str) -> list[str]:
    clean = problem_text(text).replace("’", "'").replace("‘", "'")
    for short, full in (("isn't", "is not"), ("aren't", "are not"), ("wasn't", "was not"),
                        ("doesn't", "does not"), ("don't", "do not"), ("didn't", "did not"),
                        ("can't", "cannot"), ("couldn't", "could not"), ("won't", "will not")):
        clean = re.sub(r"\b" + re.escape(short) + r"\b", full, clean, flags=re.I)
    return [part.strip(" ,:") for part in re.split(
        r"[.!?;]+(?:\s+|$)|\b(?:but|however|although|whereas|yet|and)\b",
        clean, flags=re.I) if part.strip(" ,:")]


def resource_concern(text: str) -> bool:
    """A measurement alone is not a fault. Require a reported consequence or request."""
    clean = problem_text(text)
    if re.search(r"\b(?:low|normal|normal\s+range|idle|healthy|fine)\b", clean, re.I):
        return False
    return bool(re.search(r"\b(?:high|excessive|heavy|spik(?:e|es|ing)|warning|pressure|saturat(?:ed|ion))\b", clean, re.I)
                and re.search(r"\b(?:slow|sluggish|frozen|freez(?:es|ing)|unresponsive|warning|problem|issue|fault|"
                              r"why|fix|resolve|troubleshoot|diagnose)\b", clean, re.I))
