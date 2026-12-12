"""Ready-made descriptions of what usually lacks clearance on a shoot. Each one is asked as a `boxes` question."""

PRESETS: dict[str, dict] = {
    "faces": {
        "label": "Faces",
        "ask": "Every human face, including faces seen from the side, small faces in the background and faces partly hidden.",
    },
    "minors": {
        "label": "Minors",
        "ask": "Every face of a child, baby or teenager who looks under 18, including small faces in the background.",
    },
    "minors-body": {
        "label": "Minors (whole body)",
        "ask": "Every child, baby or teenager who looks under 18, the whole person.",
    },
    "people": {
        "label": "Whole people",
        "ask": "Every person, the whole body.",
    },
    "plates": {
        "label": "License plates",
        "ask": "Every vehicle license plate.",
    },
    "logos": {
        "label": "Logos and brands",
        "ask": "Every brand logo, trademark or brand name printed on clothing, products, bags, signs or vehicles.",
    },
    "screens": {
        "label": "Screens",
        "ask": "Every phone, laptop, tablet, TV or monitor screen that shows an image or text.",
    },
    "documents": {
        "label": "Documents and name tags",
        "ask": "Every readable document, ID card, name tag, address or house number.",
    },
}

DEFAULT = ["faces"]

# A policy says WHY something is hidden. It switches on presets and goes into the report word for word.
POLICIES: dict[str, dict] = {
    "no-releases": {
        "label": "No appearance releases on file",
        "presets": ["faces"],
        "text": "No appearance releases are on file for this footage, so every identifiable face is blurred. "
                "A track is left sharp only when a person marks it as cleared and says why.",
        "note_to_clear": ["blur_faces"],
        "clear_needs": "release or other reason this person may be shown",
    },
    "mx-minors": {
        "label": "Mexico: minors in political/electoral content (INE)",
        "presets": ["minors"],
        "text": "Mexico, INE \"Lineamientos para la protección de los derechos de niñas, niños y adolescentes en "
                "materia político-electoral\" (as amended by Acuerdo INE/CG527/2026). A minor who can be identified "
                "may appear only with the consent of whoever holds parental authority and, from age 6, the minor's "
                "informed opinion; otherwise the image, the voice and any other identifying data must be blurred, "
                "hidden or made unrecognizable. This tool hides the image. It does NOT process the voice or other "
                "identifying data (names said aloud, name tags, school uniforms): check those by hand.",
        "note_to_clear": ["blur_minors", "blur_minors-body"],
        "clear_needs": "consent of parents or guardians, and the minor's informed opinion if 6 or older",
    },
    "gdpr": {
        "label": "EU / GDPR: identifiable people and plates",
        "presets": ["faces", "plates", "documents"],
        "text": "EU General Data Protection Regulation. Images of an identifiable person, a license plate, a name "
                "tag or a house number are personal data (Art. 4(1)); showing them needs a lawful basis such as "
                "consent (Art. 6). Faces, plates and readable personal details are blurred unless a basis is "
                "recorded for that track.",
        "note_to_clear": ["blur_faces", "blur_plates", "blur_documents"],
        "clear_needs": "lawful basis (for example consent) for showing this person or detail",
    },
    "eo": {
        "label": "E&O insurance / broadcaster clearance: brands, screens, artwork",
        "presets": ["logos", "screens"],
        "text": "Errors and omissions (E&O) insurers and broadcasters usually ask that recognizable logos and "
                "trademarks, third-party content on screens, and artwork are cleared or not identifiable. "
                "These are blurred unless a clearance reference is recorded for that track.",
        "note_to_clear": ["blur_logos", "blur_screens"],
        "clear_needs": "clearance or license reference",
    },
}

DISCLAIMER = ("This report records what an AI-assisted tool found and what a person decided. It is not legal advice; "
              "the rules quoted are summaries. Confirm requirements with counsel for each production and territory.")


def rules_for(questions: list[str], policies: list[str]) -> list[str]:
    """Labels of the policies whose presets asked these questions."""
    return [POLICIES[p]["label"] for p in policies if {f"blur_{x}" for x in POLICIES[p]["presets"]} & set(questions)]


def expand(policies: list[str], presets_in: list[str] | None) -> list[str]:
    """Presets asked for, plus the ones each policy needs, without repeats."""
    out = list(presets_in or [])
    for p in policies:
        if p not in POLICIES:
            raise ValueError(f"unknown policy {p!r}; choose from {', '.join(POLICIES)}")
        out += [x for x in POLICIES[p]["presets"] if x not in out]
    return out


def questions(presets: list[str], blur: list[str], keep: list[str]) -> tuple[dict, dict]:
    """Return (questions for the model, {question name: human label})."""
    asked: dict[str, dict] = {}
    labels: dict[str, str] = {}
    for p in presets:
        if p not in PRESETS:
            raise ValueError(f"unknown preset {p!r}; choose from {', '.join(PRESETS)}")
        asked[f"blur_{p}"] = {"type": "boxes", "instructions": PRESETS[p]["ask"]}
        labels[f"blur_{p}"] = PRESETS[p]["label"]
    for i, text in enumerate(blur):
        asked[f"blur_custom{i}"] = {"type": "boxes", "instructions": text}
        labels[f"blur_custom{i}"] = text
    for i, text in enumerate(keep):
        asked[f"keep{i}"] = {"type": "boxes", "instructions": text}
        labels[f"keep{i}"] = text
    return asked, labels
