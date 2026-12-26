"""Advance active orders one stage per tick. Run only in development or test."""
import argparse
import logging
import time

from sqlalchemy import select

from app.commerce.service import NEXT, advance
from app.config import settings
from app.db.models import Order

log = logging.getLogger(__name__)


def tick(session_factory):
    with session_factory.begin() as db:
        orders = list(db.scalars(select(Order).where(Order.status.in_(NEXT))
                                 .order_by(Order.id).with_for_update(skip_locked=True)))
        for order in orders:
            advance(db, order.user_id, order.id)
        return len(orders)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--interval", type=float, default=30)
    args = parser.parse_args()
    if settings.app_env not in ("development", "test"):
        parser.error("Simulator is available only in development or test")
    if args.interval <= 0:
        parser.error("Interval must be positive")
    from app.db.session import SessionLocal
    logging.basicConfig(level=logging.INFO)
    try:
        while True:
            print(f"Advanced {tick(SessionLocal)} orders.")
            if not args.watch:
                break
            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
