import json

genres = [
    "acoustic chicago blues cape verdean", "afro-jazz", "portuguese breakbeat", "ambient house 16-bit",
    "korean pacific reggae", "saxophone afro house", "hypnagogic pacific reggae", "new orleans grunge",
    "koto gnawa", "arabic reggae", "cajun griot", "choral celtic", "dakar afro-cuban jazz",
    "dark goa trance", "soulful bubblegum dance", "sertanejo southern rock", "hypnagogic goa trance",
    "grunge cumbia", "ambient dub boogie", "saxophone tuareg", "arabic mariachi"
]

with open("genres_cache.json", "w") as f:
    json.dump(genres, f)
print(f"Seeded {len(genres)} genres to genres_cache.json")
