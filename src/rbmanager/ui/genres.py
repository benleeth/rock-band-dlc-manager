def genre_name(raw):
    names = {
        "classicrock": "Classic Rock",
        "indierock": "Indie Rock",
        "hardrock": "Hard Rock",
        "southernrock": "Southern Rock",
        "newwave": "New Wave",
        "numetal": "Nu Metal",
        "poprock": "Pop Rock",
        "hiphoprap": "Hip-Hop / Rap",
        "rbsoulfunk": "R&B / Soul / Funk",
        "popdanceelectronic": "Pop / Dance / Electronic",
        "metal": "Metal",
        "glam": "Glam",
        "other": "Other",
        "prog": "Progressive",
        "jrock": "J-Rock",
    }
    return names.get(raw.casefold(), raw.replace("_", " ").title()) if raw else "Unknown"
