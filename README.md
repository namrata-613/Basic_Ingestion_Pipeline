# BTS ARIRANG Tour Setlist Pipeline

A daily batch ETL pipeline that fetches BTS concert setlists from the [setlist.fm](https://www.setlist.fm/) API, stores the raw data in a staging database, cleans it, and rebuilds a star-schema data warehouse in MySQL. The warehouse is then queried with SQL to find out which "surprise" songs were performed in which city.

Built as a mini project on big data and enterprise data warehousing (EDW).

---

## What it does

1. **Extracts** the newest setlists from the setlist.fm API (with retries, backoff and rate-limit handling).
2. **Loads the raw data** into a staging database (`source_db`) exactly as received, and detects new or edited setlists using the API's `versionId`.
3. **Transforms** the data: keeps only ARIRANG tour shows, drops tape entries (intros and interludes), and flags each song as *core* or *surprise*.
4. **Loads a star schema** into a warehouse database (`warehouse_db`) in a single transaction.
5. **Logs every run** to a log file and to a `run_audit` table, and repeats once a day.

## Architecture

```
setlist.fm API
      |
  extract.py        fetch pages, retries, backoff
      |
  load.py           load_raw()  ->  source_db.raw_setlists   (untouched JSON)
      |
  pipeline.py       read_all_raw()  (the whole tour, not just today's fetch)
      |
  transform.py      filter, flatten, flag surprises
      |
  load.py           load_warehouse()  ->  warehouse_db  (star schema)
      |
  SQL analysis

scheduler.py starts pipeline.py every day; pipeline.py writes each run to run_audit.
```

## Project structure

```
.
├── extract.py        # API client: paging, retries, exponential backoff, rate limits
├── transform.py      # cleaning, flattening, surprise-song logic (no database access)
├── load.py           # staging upsert + warehouse load (the only file that writes data)
├── pipeline.py       # orchestrates one run, full vs daily mode, audit + logging
├── scheduler.py      # runs pipeline.py once a day
├── scratch/          # exploration scripts used to study the API
├── requirements.txt
├── .env              # secrets (NOT in the repo)
└── logs/             # created at runtime (NOT in the repo)
```

## Tech stack

- Python 3.12
- MySQL 8 (MySQL Workbench for querying)
- `requests`, `pandas`, `SQLAlchemy` + `PyMySQL`, `schedule`, `python-dotenv`

---

## Setup

### 1. Get an API key

Request a free, non-commercial API key from your [setlist.fm](https://www.setlist.fm/) account (API section). The key allows up to 2 requests per second and 1,440 per day.

### 2. Create the databases

Run in MySQL Workbench (use your own user name and password):

```sql
CREATE DATABASE source_db    CHARACTER SET utf8mb4;
CREATE DATABASE warehouse_db CHARACTER SET utf8mb4;

CREATE USER 'etl_user'@'localhost' IDENTIFIED BY 'choose_a_strong_password';
GRANT ALL ON source_db.*    TO 'etl_user'@'localhost';
GRANT ALL ON warehouse_db.* TO 'etl_user'@'localhost';
```

### 3. Create the tables

<details>
<summary>Click to show the schema</summary>

```sql
USE source_db;

CREATE TABLE raw_setlists (
    setlist_id          VARCHAR(50) PRIMARY KEY,   -- setlist.fm show id
    event_date          DATE,
    source_url          VARCHAR(300),              -- attribution link
    payload             JSON,                      -- the show exactly as received
    fetched_at          DATETIME DEFAULT CURRENT_TIMESTAMP,
    last_updated        DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    version_id          VARCHAR(50),               -- changes when the setlist is edited
    source_last_updated DATETIME                   -- API's own last-edited time
);

USE warehouse_db;

CREATE TABLE dim_date (
    date_key  INT PRIMARY KEY,                     -- e.g. 20261024
    full_date DATE,
    year      SMALLINT,
    month     TINYINT,
    day       TINYINT,
    day_name  VARCHAR(10)
);

CREATE TABLE dim_venue (
    venue_key    INT AUTO_INCREMENT PRIMARY KEY,
    venue_id     VARCHAR(20) UNIQUE,
    venue_name   VARCHAR(150),
    city         VARCHAR(100),
    state        VARCHAR(100),
    country_code CHAR(2),
    country      VARCHAR(100),
    latitude     DECIMAL(9,6),
    longitude    DECIMAL(9,6)
);

CREATE TABLE dim_song (
    song_key  INT AUTO_INCREMENT PRIMARY KEY,
    song_name VARCHAR(150) UNIQUE
);

CREATE TABLE dim_show (
    show_id    VARCHAR(50) PRIMARY KEY,
    show_info  VARCHAR(500),
    source_url VARCHAR(300)
);

CREATE TABLE fact_performance (
    show_id       VARCHAR(50),
    song_position SMALLINT,
    date_key      INT,
    venue_key     INT,
    song_key      INT,
    set_name      VARCHAR(50),
    is_encore     BOOLEAN,
    is_surprise   BOOLEAN DEFAULT FALSE,
    song_info     VARCHAR(255),
    PRIMARY KEY (show_id, song_position),
    FOREIGN KEY (show_id)   REFERENCES dim_show(show_id),
    FOREIGN KEY (date_key)  REFERENCES dim_date(date_key),
    FOREIGN KEY (venue_key) REFERENCES dim_venue(venue_key),
    FOREIGN KEY (song_key)  REFERENCES dim_song(song_key)
);

CREATE TABLE run_audit (
    run_id        INT AUTO_INCREMENT PRIMARY KEY,
    started_at    DATETIME,
    finished_at   DATETIME,
    status        VARCHAR(10),                     -- RUNNING / SUCCESS / FAILED
    rows_fetched  INT,
    rows_loaded   INT,
    error_message TEXT
);
```

</details>

### 4. Configure the environment

Create a `.env` file in the project folder (never commit it):

```
SETLISTFM_API_KEY=your_api_key
ARTIST_MBID=0d79fe8e-ba27-4859-bb8c-2f255f346853

DB_USER=etl_user
DB_PASSWORD=your_password
DB_HOST=localhost
DB_NAME_SOURCE=source_db
DB_NAME_DW=warehouse_db
```

`ARTIST_MBID` is BTS's MusicBrainz id, which setlist.fm uses to identify the artist.

### 5. Install the dependencies

```
git clone https://github.com/namrata-613/Basic_Ingestion_Pipeline.git
cd Basic_Ingestion_Pipeline
pip install -r requirements.txt
```

---

## Running it

**One run** (the first run automatically does a full load back to 1 April 2026; every later run fetches only the newest page):

```
python pipeline.py
```

**Every day** (the window must stay open and the PC awake):

```
python scheduler.py
```

The daily time is set by `RUN_AT` in `scheduler.py`. Windows Task Scheduler can also start `pipeline.py` daily without a window.

Each module can be run on its own for testing: `python extract.py`, `python transform.py`, `python load.py`.

## Settings

| File | Setting | Meaning |
|---|---|---|
| `extract.py` | `REQUEST_DELAY` = 0.6 | seconds between pages (API limit: 2 requests/second) |
| `extract.py` | `MAX_RETRIES` = 4, `TIMEOUT` = 30 | attempts per page, seconds to wait for an answer |
| `transform.py` | `TOUR_NAME` = "ARIRANG" | only this tour is kept |
| `transform.py` | `CORE_RATE` = 0.5 | share of shows a song must appear in to count as core |
| `pipeline.py` | `TOUR_START` | how far back a full load goes |
| `pipeline.py` | `DAILY_PAGES` = 1 | pages fetched per daily run (20 shows per page) |
| `scheduler.py` | `RUN_AT` | time of the daily run (24-hour clock) |

---

## The data model

A star schema in `warehouse_db`. Each row of `fact_performance` is **one song performed at one show**.

```
                 dim_show
                    |
 dim_date ---- fact_performance ---- dim_venue
                    |
                 dim_song

 run_audit  (separate log table, one row per pipeline run)
```

## How "surprise songs" are found

setlist.fm has no surprise flag, so it is derived. Every show has a fixed list of **core songs**, plus a couple of extra slots filled by different songs from show to show.

- A song played in at least 50% of all shows is **core**. This tour has 21 core songs.
- Every other song is a **surprise** (`is_surprise = 1`).

Unlike a "played rarely" rule, this keeps a song flagged as a surprise even when it returns in several cities. Most shows have exactly 2 surprises; the two anniversary shows in Busan (12 and 13 June) had more.

## Design decisions

- **Staging keeps everything.** `raw_setlists` stores the full JSON of every show, including festival appearances and future shows without songs. Filtering happens only when building the warehouse.
- **Idempotent loads.** Running the pipeline twice gives identical data. Staging compares `versionId`, dimensions use upserts or `INSERT IGNORE`, and the fact table is rebuilt.
- **The warehouse is rebuilt from all staged shows** on each run, so core/surprise flags stay correct as the tour grows.
- **One transaction for the warehouse load.** A failure part-way leaves the previous data untouched.
- **Tape entries are dropped.** Recorded intros and interludes (such as "Ment") are not performed songs, and entering them is inconsistent across setlists, so they would distort song positions.
- **Failures are recorded.** Every run writes a row to `run_audit` (SUCCESS or FAILED with the error) and to `logs/pipeline.log`.

## Error handling

| API response | Behaviour |
|---|---|
| 200 | return the data |
| 404 | end of results |
| 429 (too many requests) | wait as long as the API says, then retry |
| 5xx, timeout, network error | exponential backoff (2, 4, 8, 16 seconds), up to 4 attempts |
| 400 / 401 / 403 | stop immediately (retrying cannot fix a bad key) |

## Example queries

```sql
-- How many different surprise songs did each city get?
SELECT v.city,
       COUNT(DISTINCT f.show_id)   AS shows,
       COUNT(DISTINCT s.song_name) AS distinct_surprises
FROM fact_performance f
JOIN dim_venue v USING (venue_key)
JOIN dim_song  s USING (song_key)
WHERE f.is_surprise
GROUP BY v.city
ORDER BY distinct_surprises DESC;

-- Surprise songs that came back in more than one city
SELECT s.song_name,
       COUNT(DISTINCT v.city) AS cities,
       COUNT(*)               AS times_performed
FROM fact_performance f
JOIN dim_venue v USING (venue_key)
JOIN dim_song  s USING (song_key)
WHERE f.is_surprise
GROUP BY s.song_name
HAVING cities > 1
ORDER BY cities DESC, times_performed DESC;

-- Failed pipeline runs
SELECT run_id, started_at, error_message
FROM run_audit
WHERE status = 'FAILED'
ORDER BY started_at DESC;
```

## Testing performed

- First full load, then a second identical run: raw load reports 0 new / 0 changed, and warehouse counts are unchanged.
- A simulated edited show and a simulated missing show: the next run reports 1 changed and 1 new, and the warehouse ends up identical.
- A wrong API key: the run fails immediately with HTTP 403, is recorded as FAILED in `run_audit`, and the warehouse is left untouched.
- The scheduler fired at the configured time and ran the full pipeline.

## Limitations

- Setlists on setlist.fm are entered by fans, so a show can be incomplete for a few hours after it ends. The daily run picks up later edits through `versionId`.
- When a show changes, its previous version in `raw_setlists` is overwritten, so the pipeline can tell that a show changed but not what changed.
- `scheduler.py` only runs while the script is running and the PC is on.
- `audit_start()` runs before the `try` block in `run()`, so if MySQL is down at that exact moment the scheduler stops and has to be restarted.
- A show without a tour name on setlist.fm is skipped, even if it is really a tour stop.

---

## Data source and attribution

Setlist data: concert setlists on [setlist.fm](https://www.setlist.fm/). Data is used through the setlist.fm API for non-commercial, educational purposes under its [API terms](https://www.setlist.fm/). The data itself is not included in this repository and should not be republished.

This project is not affiliated with or endorsed by setlist.fm, BTS or HYBE.
