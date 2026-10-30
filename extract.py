import os
import time
import logging
from datetime import datetime, date

import requests
from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

API_KEY = os.getenv("SETLISTFM_API_KEY")
MBID = os.getenv("ARTIST_MBID")
BASE_URL = "https://api.setlist.fm/rest/1.0"

REQUEST_DELAY = 0.6   # seconds between requests (limit is 2 per second)
MAX_RETRIES = 4
TIMEOUT = 30          # seconds before giving up on one request


class ExtractError(Exception):
    """Raised when the API can't be read after retrying."""


def make_session():
    """One reusable connection with the headers every request needs."""
    session = requests.Session()
    session.headers.update({
        "x-api-key": API_KEY,
        "Accept": "application/json",
        "Accept-Language": "en",
    })
    return session


def fetch_page(session, page):
    """Fetch one page of setlists, retrying on temporary failures.
    Returns the parsed JSON, or None if the page doesn't exist."""
    url = f"{BASE_URL}/artist/{MBID}/setlists"

    for attempt in range(1, MAX_RETRIES + 1):
        wait = 2 ** attempt   # 2, 4, 8, 16 seconds

        try:
            r = session.get(url, params={"p": page}, timeout=TIMEOUT)
        except (requests.Timeout, requests.ConnectionError) as e:
            logger.warning("Page %s attempt %s: network error (%s)", page, attempt, e)
            time.sleep(wait)
            continue

        if r.status_code == 200:
            return r.json()

        if r.status_code == 404:
            logger.info("Page %s not found (no more results)", page)
            return None

        if r.status_code == 429:
            retry_after = r.headers.get("Retry-After", "")
            wait = int(retry_after) if retry_after.isdigit() else wait
            logger.warning("Page %s attempt %s: rate limited, waiting %ss",
                           page, attempt, wait)
            time.sleep(wait)
            continue

        if r.status_code >= 500:
            logger.warning("Page %s attempt %s: server error %s",
                           page, attempt, r.status_code)
            time.sleep(wait)
            continue

        # 400 / 401 / 403 etc: retrying won't help
        raise ExtractError(f"Page {page}: HTTP {r.status_code} - {r.text[:200]}")

    raise ExtractError(f"Page {page}: failed after {MAX_RETRIES} attempts")


def parse_event_date(show):
    """setlist.fm dates look like '24-10-2026' (day-month-year)."""
    return datetime.strptime(show["eventDate"], "%d-%m-%Y").date()


def fetch_setlists(since=None, max_pages=None):
    """Fetch setlists newest-first.
    since:     stop once shows are older than this date (a datetime.date)
    max_pages: stop after this many pages (daily runs only need 1-2)
    Returns a list of raw show dictionaries."""
    session = make_session()
    shows = []
    page = 1

    while True:
        data = fetch_page(session, page)
        if data is None:
            break

        batch = data.get("setlist", [])
        total_pages = -(-data["total"] // data["itemsPerPage"])   # round up
        logger.info("Fetched page %s/%s (%s shows)", page, total_pages, len(batch))

        reached_cutoff = False
        for show in batch:
            if since and parse_event_date(show) < since:
                reached_cutoff = True   # everything after this is older
            else:
                shows.append(show)

        if reached_cutoff:
            logger.info("Reached cutoff date %s, stopping", since)
            break
        if page >= total_pages:
            break
        if max_pages and page >= max_pages:
            logger.info("Reached max_pages=%s, stopping", max_pages)
            break

        page += 1
        time.sleep(REQUEST_DELAY)

    logger.info("Extract finished: %s shows", len(shows))
    return shows


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    result = fetch_setlists(since=date(2026, 4, 1))
    print("Shows fetched:", len(result))
    if result:
        print("Newest:", result[0]["eventDate"])
        print("Oldest:", result[-1]["eventDate"])