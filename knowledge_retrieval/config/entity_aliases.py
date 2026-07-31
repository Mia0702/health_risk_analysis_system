"""Entity aliases for knowledge retrieval matching."""

ENTITY_ALIASES = {
    "魚油": ["魚油", "深海魚油", "omega-3", "omega 3", "omega3", "fish oil"],
    "抗凝血劑": [
        "抗凝血劑",
        "抗凝血藥",
        "抗凝血藥物",
        "血液稀釋劑",
        "anticoagulant",
        "warfarin",
        "華法林",
    ],
    "華法林": ["華法林", "warfarin", "coumarin"],
    "非類固醇抗發炎藥": ["非類固醇抗發炎藥", "NSAIDs", "NSAID", "ibuprofen", "naproxen"],
    "降血壓藥": ["降血壓藥", "降血壓藥物", "antihypertensive"],
    "降血脂藥": [
        "降血脂藥",
        "降血脂藥物",
        "降血脂西藥",
        "statin",
        "statins",
        "statin類降血脂西藥",
    ],
    "紅麴": ["紅麴", "紅曲", "red yeast rice"],
}


def get_aliases(term: str) -> list[str]:
    """Return all known aliases for a term, or [term] if not found."""
    term_lower = term.lower()
    for key, aliases in ENTITY_ALIASES.items():
        for alias in aliases:
            if alias.lower() == term_lower:
                return [a.lower() for a in aliases]
    return [term.lower()]
