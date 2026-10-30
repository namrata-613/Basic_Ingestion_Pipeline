import os, json, requests
from dotenv import load_dotenv

load_dotenv()
API_KEY = os.getenv("SETLISTFM_API_KEY")
MBID = os.getenv("ARTIST_MBID")

BASE = "https://api.setlist.fm/rest/1.0"
HEADERS = {
    "x-api-key": API_KEY,
    "Accept": "application/json",
    "Accept-Language": "en",
}

# 1) Is this MBID really BTS?
r = requests.get(f"{BASE}/artist/{MBID}", headers=HEADERS, timeout=30)
print("Artist check:", r.status_code)
print(r.text[:500])

# 2) Fetch page 1 of setlists
r = requests.get(f"{BASE}/artist/{MBID}/setlists",
                 headers=HEADERS, params={"p": 1}, timeout=30)
print("\nSetlists:", r.status_code)

if r.status_code == 200:
    data = r.json()
    with open("sample_response.json", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    print("Total setlists:", data["total"])
    print("Items per page:", data["itemsPerPage"])
    print("Page:", data["page"])
    print("Setlists on this page:", len(data["setlist"]))
    for s in data["setlist"][:5]:
        print(s["eventDate"], "|", s["venue"]["name"], "|",
              s["venue"]["city"]["name"])
else:
    print(r.text)