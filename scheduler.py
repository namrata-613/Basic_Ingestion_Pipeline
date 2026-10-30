import logging
import time

import schedule

from pipeline import run, setup_logging

RUN_AT = "12:00"    # daily run time, 24-hour clock


def job():
    logging.getLogger("scheduler").info("Scheduled run starting")
    run()


if __name__ == "__main__":
    setup_logging()
    log = logging.getLogger("scheduler")
    log.info("Scheduler started, daily run at %s", RUN_AT)

    schedule.every().day.at(RUN_AT).do(job)
    while True:
        schedule.run_pending()
        time.sleep(30)