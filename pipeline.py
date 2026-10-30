import json
import logging
import os
from datetime import date, datetime
from logging.handlers import RotatingFileHandler

from sqlalchemy import text

from extract import fetch_setlists
from transform import transform
from load import source_engine, warehouse_engine, load_raw, load_warehouse

TOUR_START = date(2026, 4, 1)
DAILY_PAGES = 1          # newest 20 shows

logger = logging.getLogger("pipeline")


def setup_logging():
    """Log to the console and to logs/pipeline.log (max ~1 MB, 3 old copies kept)."""
    os.makedirs("logs", exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")

    file_handler = RotatingFileHandler("logs/pipeline.log", maxBytes=1_000_000,
                                       backupCount=3, encoding="utf-8")
    file_handler.setFormatter(fmt)
    console = logging.StreamHandler()
    console.setFormatter(fmt)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()
    root.addHandler(file_handler)
    root.addHandler(console)


# --- audit
def audit_start(engine):
    with engine.begin() as conn:
        result = conn.execute(text(
            "INSERT INTO run_audit (started_at, status, rows_fetched, rows_loaded) "
            "VALUES (:t, 'RUNNING', 0, 0)"), {"t": datetime.now()})
        return result.lastrowid


def audit_finish(engine, run_id, status, fetched, loaded, error=None):
    with engine.begin() as conn:
        conn.execute(text(
            "UPDATE run_audit SET finished_at = :t, status = :s, "
            "rows_fetched = :f, rows_loaded = :l, error_message = :e "
            "WHERE run_id = :id"),
            {"t": datetime.now(), "s": status, "f": fetched,
             "l": loaded, "e": error, "id": run_id})


# --- helpers
def read_all_raw(engine):
    """Every stored show, rebuilt from the JSON in staging."""
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT payload FROM raw_setlists")).fetchall()
    return [json.loads(r[0]) if isinstance(r[0], (str, bytes)) else r[0]
            for r in rows]


# --- run
def run():
    """One full pipeline run. Returns True on success, False on failure."""
    src, dw = source_engine(), warehouse_engine()
    run_id = audit_start(dw)
    logger.info("Run %s started", run_id)
    fetched = loaded = 0

    try:
        with src.connect() as conn:
            stored = conn.execute(text("SELECT COUNT(*) FROM raw_setlists")).scalar()

        if stored == 0:
            logger.info("Staging is empty: full load back to %s", TOUR_START)
            raw = fetch_setlists(since=TOUR_START)
        else:
            logger.info("Daily run: checking the newest %s pages", DAILY_PAGES)
            raw = fetch_setlists(max_pages=DAILY_PAGES)
        fetched = len(raw)

        new, changed = load_raw(src, raw)
        loaded = new + changed

        everything = read_all_raw(src)           # the whole tour, not just today's fetch
        load_warehouse(dw, transform(everything))

        audit_finish(dw, run_id, "SUCCESS", fetched, loaded)
        logger.info("Run %s SUCCESS: %s fetched, %s new/changed", run_id, fetched, loaded)
        return True

    except Exception as e:
        logger.exception("Run %s FAILED", run_id)
        try:
            audit_finish(dw, run_id, "FAILED", fetched, loaded, str(e)[:2000])
        except Exception:
            logger.exception("Could not write the failure to run_audit")
        return False


if __name__ == "__main__":
    setup_logging()
    run()