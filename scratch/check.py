import logging
from datetime import date
from collections import Counter
from extract import fetch_setlists
from transform import transform

logging.basicConfig(level=logging.WARNING)
out = transform(fetch_setlists(since=date(2026, 4, 1)))
perf = out["performances"]

print("Core songs:", perf[~perf["is_surprise"]]["song_name"].nunique())
s = perf[perf["is_surprise"]]
print("Surprises per show:", dict(Counter(s.groupby("show_id").size())))
print("Positions:", dict(sorted(Counter(s["song_position"]).items())))