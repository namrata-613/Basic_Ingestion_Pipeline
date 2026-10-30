import logging
from datetime import datetime

import pandas as pd

logger = logging.getLogger(__name__)

TOUR_NAME = "ARIRANG"
CORE_RATE = 0.5   # a song played in at least half of all shows is "core"

def parse_date(text):
    """'24-10-2026' (day-month-year) -> a date object."""
    return datetime.strptime(text, "%d-%m-%Y").date()


def flatten_show(show):
    """Turn one raw show into (show_row, venue_row, performance_rows)."""
    event_date = parse_date(show["eventDate"])
    venue = show["venue"]
    city = venue.get("city", {})
    country = city.get("country", {})
    coords = city.get("coords", {})

    show_row = {
        "show_id": show["id"],
        "show_info": show.get("info"),
        "source_url": show.get("url"),
    }
    venue_row = {
        "venue_id": venue["id"],
        "venue_name": venue["name"],
        "city": city.get("name"),
        "state": city.get("state"),
        "country_code": country.get("code"),
        "country": country.get("name"),
        "latitude": coords.get("lat"),
        "longitude": coords.get("long"),
    }

    performances = []
    position = 0   # counts real songs only; tape entries are skipped
    for s in show["sets"]["set"]:
        is_encore = "encore" in s
        set_name = s.get("name")          # None for encores
        for song in s.get("song", []):
            if song.get("tape"):
                continue                  # Ment / Interlude: not performed songs
            name = (song.get("name") or "").strip()
            if not name:
                continue
            position += 1
            performances.append({
                "show_id": show["id"],
                "song_position": position,
                "event_date": event_date,
                "date_key": int(event_date.strftime("%Y%m%d")),
                "venue_id": venue["id"],
                "song_name": name,
                "set_name": set_name,
                "is_encore": is_encore,
                "song_info": song.get("info"),
            })
    return show_row, venue_row, performances

def normalise_names(perf):
    """Different capitalisations of one name -> the most common spelling."""
    canonical = {}
    for name in perf["song_name"].value_counts().index:   # most common first
        canonical.setdefault(name.lower(), name)
    perf["song_name"] = perf["song_name"].str.lower().map(canonical)
    return perf

def flag_surprises(perf, core_rate=CORE_RATE):
    """Core = played in at least `core_rate` of all shows. Everything else is a surprise."""
    n_shows = perf["show_id"].nunique()
    shows_per_song = perf.groupby("song_name")["show_id"].nunique()
    core = set(shows_per_song[shows_per_song / n_shows >= core_rate].index)
    perf["is_surprise"] = ~perf["song_name"].isin(core)
    return perf, shows_per_song


def transform(raw_shows):
    """Raw API shows -> dict of clean DataFrames."""
    shows, venues, perfs = [], [], []
    skipped_tour = skipped_empty = 0

    for show in raw_shows:
        tour = show.get("tour", {}).get("name")
        if tour != TOUR_NAME:
            logger.info("Skipped show %s %s (tour: %s)",
                        show["eventDate"], show["venue"]["city"]["name"], tour)
            skipped_tour += 1
            continue
        if not show.get("sets", {}).get("set"):
            logger.info("Skipped show %s %s (no setlist yet)",
                        show["eventDate"], show["venue"]["city"]["name"])
            skipped_empty += 1
            continue

        show_row, venue_row, rows = flatten_show(show)
        shows.append(show_row)
        venues.append(venue_row)
        perfs.extend(rows)

    perf = pd.DataFrame(perfs)
    perf = normalise_names(perf)
    perf, shows_per_song = flag_surprises(perf)

    result = {
        "shows": pd.DataFrame(shows).drop_duplicates("show_id"),
        "venues": pd.DataFrame(venues).drop_duplicates("venue_id"),
        "songs": pd.DataFrame({"song_name": sorted(perf["song_name"].unique())}),
        "performances": perf,
        "shows_per_song": shows_per_song,
    }
    logger.info("Transform finished: %s shows kept, %s skipped (other tour), "
                "%s skipped (empty), %s performance rows",
                len(result["shows"]), skipped_tour, skipped_empty, len(perf))
    return result


if __name__ == "__main__":
    from datetime import date
    from extract import fetch_setlists

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    out = transform(fetch_setlists(since=date(2026, 4, 1)))

    print("\nShows:", len(out["shows"]), "| Venues:", len(out["venues"]),
          "| Songs:", len(out["songs"]), "| Rows:", len(out["performances"]))
    print("\nRarest songs (number of shows they appeared in):")
    print(out["shows_per_song"].sort_values().head(10))
    print("\nSample rows:")
    print(out["performances"].head(5).to_string())