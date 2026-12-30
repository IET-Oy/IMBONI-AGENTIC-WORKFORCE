"""Suggests what kind of document a file is, from words in its name and first pages.

Simple rules, no AI. People see it marked as a suggestion and can change it."""

import re
from typing import Literal

Category = Literal[
    "policy",
    "procedure",
    "contract",
    "finance",
    "report",
    "personnel",
    "technical",
    "marketing",
    "correspondence",
    "other",
]

# English, with common words in Finnish, French, Spanish and German.
_WORDS: dict[Category, str] = {
    "policy": r"polic(?:y|ies)|code of conduct|guidelines?|politique|pol[ií]tica|richtlinie"
    r"|käytäntö",
    "procedure": r"procedures?|sops?|checklists?|work instructions?|step \d|how to|ohje\w*"
    r"|procédure|procedimiento|anleitung",
    "contract": r"contracts?|agreements?|lease|terms and conditions|hereinafter|governing law|nda"
    r"|sopimus|contrat|contrato|vertrag",
    "finance": r"invoices?|budgets?|balance sheet|profit and loss|vat|expenses?|receipts?|payments?"
    r"|lasku|talousarvio|facture|factura|rechnung",
    "report": r"reports?|summary|findings|quarterly|annual|raportti|rapport|informe|bericht",
    "personnel": r"cv|curriculum vitae|resume|salary|payroll|employment|job description"
    r"|annual leave|työsuhde|salaire|nómina|gehalt",
    "technical": r"api|specifications?|architecture|server|database|installation|user manual"
    r"|requirements",
    "marketing": r"campaigns?|brand|press release|social media|target audience|newsletter",
    "correspondence": r"dear (?:sir|madam|mr|ms|all|team)|kind regards|sincerely|best regards"
    r"|ystävällisin terveisin|cordialement|atentamente|freundlichen grüßen",
}
_FOUND = {
    category: re.compile(rf"(?<!\w)(?:{words})(?!\w)", re.IGNORECASE)
    for category, words in _WORDS.items()
}


def suggest(name: str, text: str) -> Category:
    """A word in the name says more than one in the text."""
    title = re.sub(r"[_\-.]+", " ", name)
    scores = {
        category: 4 * len(set(pattern.findall(title.lower())))
        + len(set(pattern.findall(text[:4000].lower())))
        for category, pattern in _FOUND.items()
    }
    best = max(scores, key=lambda category: scores[category])
    return best if scores[best] >= 2 else "other"
