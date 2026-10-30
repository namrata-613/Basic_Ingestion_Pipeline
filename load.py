import os
import json
import logging
from datetime import datetime, timezone
from urllib.parse import quote_plus

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()
logger = logging.getLogger(__name__)


def make_engine(db_name):
    user = os.getenv("DB_USER")
    password = quote_plus(os.getenv("DB_PASSWORD", ""))
    host = os.getenv("DB_HOST", "localhost")
    url = f"mysql+pymysql://{user}:{password}@{host}/{db_name}?charset=utf8mb4"
    return create_engine(url, pool_pre_ping=True)


def source_engine():
    return make_engine(os.getenv("DB_NAME_SOURCE"))


def warehouse_engine():
    return make_engine(os.getenv("DB_NAME_DW"))


def records(df):
    """DataFrame -> list of dicts, with NaN turned into None (SQL NULL)."""
    return df.astype(object).where(df.notna(), None).to_dict("records")


def parse_updated(value):
    """'2026-10-25T04:41:10.983+0000' -> naive UTC datetime."""

    if not value:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            dt = datetime.strptime(value, fmt)
            return dt.astimezone(timezone.utc).replace(tzinfo=None)
        except ValueError:
            continue
    return None


# --- staging
def load_raw(engine, raw_shows):

    """Upsert raw shows into source_db.raw_setlists.
    Returns (new_count, changed_count)."""

    new = changed = 0
    rows = []

    with engine.begin() as conn:
        existing = dict(conn.execute(
            text("SELECT setlist_id, version_id FROM raw_setlists")).fetchall())

        for s in raw_shows:
            old_version = existing.get(s["id"])
            if old_version is None:
                new += 1
            elif old_version != s.get("versionId"):
                changed += 1
            else:
                continue                      # unchanged, nothing to do

            rows.append({
                "setlist_id": s["id"],
                "event_date": datetime.strptime(s["eventDate"], "%d-%m-%Y").date(),
                "source_url": s.get("url"),
                "payload": json.dumps(s, ensure_ascii=False),
                "version_id": s.get("versionId"),
                "updated": parse_updated(s.get("lastUpdated")),
            })

        if rows:
            conn.execute(text("""
                INSERT INTO raw_setlists
                    (setlist_id, event_date, source_url, payload,
                     version_id, source_last_updated)
                VALUES
                    (:setlist_id, :event_date, :source_url, :payload,
                     :version_id, :updated)
                ON DUPLICATE KEY UPDATE
                    event_date = VALUES(event_date),
                    source_url = VALUES(source_url),
                    payload = VALUES(payload),
                    version_id = VALUES(version_id),
                    source_last_updated = VALUES(source_last_updated)
            """), rows)

    logger.info("Raw load: %s new, %s changed, %s unchanged",
                new, changed, len(raw_shows) - new - changed)
    return new, changed


# -------------------------------------------------------------- warehouse
def load_dim_date(conn, start="2026-04-01", end="2027-12-31"):
    days = pd.date_range(start, end)
    rows = [{"date_key": int(d.strftime("%Y%m%d")), "full_date": d.date(),
             "year": d.year, "month": d.month, "day": d.day,
             "day_name": d.day_name()} for d in days]
    conn.execute(text("""
        INSERT IGNORE INTO dim_date
            (date_key, full_date, year, month, day, day_name)
        VALUES (:date_key, :full_date, :year, :month, :day, :day_name)
    """), rows)


def load_warehouse(engine, t):
    """Load the dimensions and rebuild the fact table in ONE transaction."""
    perf = t["performances"].copy()

    with engine.begin() as conn:
        load_dim_date(conn)

        conn.execute(text("""
            INSERT INTO dim_venue
                (venue_id, venue_name, city, state, country_code,
                 country, latitude, longitude)
            VALUES
                (:venue_id, :venue_name, :city, :state, :country_code,
                 :country, :latitude, :longitude)
            ON DUPLICATE KEY UPDATE
                venue_name = VALUES(venue_name), city = VALUES(city),
                state = VALUES(state), country_code = VALUES(country_code),
                country = VALUES(country), latitude = VALUES(latitude),
                longitude = VALUES(longitude)
        """), records(t["venues"]))

        conn.execute(text("INSERT IGNORE INTO dim_song (song_name) "
                          "VALUES (:song_name)"), records(t["songs"]))

        conn.execute(text("""
            INSERT INTO dim_show (show_id, show_info, source_url)
            VALUES (:show_id, :show_info, :source_url)
            ON DUPLICATE KEY UPDATE
                show_info = VALUES(show_info), source_url = VALUES(source_url)
        """), records(t["shows"]))

        # look up the surrogate keys MySQL assigned
        venue_map = {vid: key for key, vid in conn.execute(
            text("SELECT venue_key, venue_id FROM dim_venue"))}
        song_map = {name.casefold(): key for key, name in conn.execute(
            text("SELECT song_key, song_name FROM dim_song"))}

        perf["venue_key"] = perf["venue_id"].map(venue_map)
        perf["song_key"] = perf["song_name"].str.casefold().map(song_map)
        if perf[["venue_key", "song_key"]].isna().any().any():
            raise ValueError("Some performances have no matching dimension key")

        cols = ["show_id", "song_position", "date_key", "venue_key", "song_key",
                "set_name", "is_encore", "is_surprise", "song_info"]

        conn.execute(text("DELETE FROM fact_performance"))
        perf[cols].to_sql("fact_performance", conn, if_exists="append",
                          index=False, method="multi", chunksize=500)

    logger.info("Warehouse load: %s shows, %s venues, %s songs, %s fact rows",
                len(t["shows"]), len(t["venues"]), len(t["songs"]), len(perf))


if __name__ == "__main__":
    from datetime import date
    from extract import fetch_setlists
    from transform import transform

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    raw = fetch_setlists(since=date(2026, 4, 1))
    load_raw(source_engine(), raw)
    load_warehouse(warehouse_engine(), transform(raw))