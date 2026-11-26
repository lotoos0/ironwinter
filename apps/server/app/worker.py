"""Background session maintenance. Gameplay event processing is introduced in M1."""
import logging
import signal
from datetime import UTC, datetime
from threading import Event
from types import FrameType

from sqlalchemy import delete
from sqlalchemy.exc import SQLAlchemyError

from app.database import sessions
from app.models import LoginSession

stop = Event()
logging.basicConfig(level=logging.INFO, format='{"level":"%(levelname)s","message":"%(message)s"}')


def shutdown(signum: int, frame: FrameType | None) -> None:
    stop.set()


def main() -> None:
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    while not stop.is_set():
        try:
            with sessions.begin() as db:
                db.execute(delete(LoginSession).where(LoginSession.expires_at <= datetime.now(UTC)))
        except SQLAlchemyError:
            logging.error("Session maintenance failed; retrying")
        stop.wait(30)


if __name__ == "__main__":
    main()
