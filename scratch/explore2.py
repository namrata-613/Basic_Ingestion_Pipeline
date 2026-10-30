import json

with open("sample_response.json", encoding="utf-8") as f:
    data = json.load(f)

# One line per show on this page
for s in data["setlist"]:
    sets = s.get("sets", {}).get("set", [])
    n_songs = sum(len(x.get("song", [])) for x in sets)
    tour = s.get("tour", {}).get("name", "-")
    print(s["eventDate"], "|", s["venue"]["city"]["name"], "|",
          tour, "|", n_songs, "songs |", len(sets), "sets")

# Field names of one show
print("\nFields in a show:", list(data["setlist"][0].keys()))

# One full show that has songs
for s in data["setlist"]:
    sets = s.get("sets", {}).get("set", [])
    if sets:
        print("\n--- Example show:", s["eventDate"], s["venue"]["name"], "---")
        print(json.dumps(s, indent=2, ensure_ascii=False)[:3500])
        break