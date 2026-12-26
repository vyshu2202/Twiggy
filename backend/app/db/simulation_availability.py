"""Preview or apply a NULL-only backfill for a supplied simulation catalog."""
import argparse
import getpass
import ipaddress
import os
import warnings
from pathlib import Path

from sqlalchemy import func, select, text, tuple_, update
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.db.importer import DEFAULT_DIR, load_catalog
from app.db.models import Dish


def is_local_address(host):
    if not host or host.lower().rstrip(".") == "localhost" or host.lower().rstrip(".").endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host.split("/")[0])
        return address.is_loopback or address.is_unspecified
    except ValueError:
        return False


def validate_target(url_string, expected_host, expected_database, *, require_remote=False):
    """Check the connection destination without displaying the connection string."""
    if any(os.getenv(key) for key in ("PGHOSTADDR", "PGSERVICE", "PGOPTIONS")):
        raise ValueError("Connection overrides are not allowed for a verified target")
    url = make_url(url_string)
    if url.drivername != "postgresql+psycopg" or not url.host or not url.database:
        raise ValueError("A PostgreSQL psycopg target is required")
    # Connection options must not override the host or database checked here.
    if set(url.query) - {"sslmode", "sslrootcert", "connect_timeout", "application_name"}:
        raise ValueError("Unsupported connection options for a verified target")
    if url.host.lower().rstrip(".") != expected_host.lower().rstrip(".") or url.database != expected_database:
        raise ValueError("Configured target does not match the expected host and database")
    if require_remote:
        if is_local_address(url.host) or url.database.lower().endswith(("_test", "_eval")):
            raise ValueError("A remote non-test database is required")
        if url.query.get("sslmode", os.getenv("PGSSLMODE")) not in ("require", "verify-ca", "verify-full"):
            raise ValueError("TLS is required for a remote target")


def verify_connection(session, expected_database, *, require_remote=False):
    database, server_address = session.execute(text(
        "SELECT current_database(), inet_server_addr()::text"
    )).one()
    if database != expected_database or (require_remote and is_local_address(server_address)):
        raise ValueError("Connected database does not match the expected target")


def backfill(session, dishes, *, simulation_mode, apply=False):
    if not simulation_mode:
        raise ValueError("SIMULATION_CATALOGUE_MODE must be enabled")
    count = 0
    for start in range(0, len(dishes), 250):
        pairs = [(d["id"], d["restaurant_id"]) for d in dishes[start:start + 250]]
        scope = (tuple_(Dish.id, Dish.restaurant_id).in_(pairs), Dish.available.is_(None))
        if apply:
            count += session.execute(update(Dish).where(*scope).values(available=True)).rowcount
        else:
            count += session.scalar(select(func.count()).select_from(Dish).where(*scope))
    return count


def execute_backfill(session_factory, dishes, *, apply=False, expected_database=None, require_remote=False):
    with session_factory.begin() as session:
        if expected_database:
            verify_connection(session, expected_database, require_remote=require_remote)
        return backfill(session, dishes, simulation_mode=True, apply=apply)


def read_private_target():
    """Read the expected target without echoing it or falling back to visible input."""
    if not settings.database_url:
        raise ValueError("DATABASE_URL is not configured")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        host = getpass.getpass("Expected external hostname (hidden): ").strip()
        database = getpass.getpass("Expected database name (hidden): ").strip()
    if not all((host, database)):
        raise ValueError("Both target values are required")
    return host, database


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--format", choices=("json", "csv"), default="json")
    parser.add_argument("--apply", action="store_true", help="Commit the NULL-only backfill")
    parser.add_argument("--expected-host", help="Expected PostgreSQL hostname, without credentials")
    parser.add_argument("--expected-database", help="Expected PostgreSQL database name")
    parser.add_argument("--require-remote", action="store_true", help="Require a remote TLS connection")
    parser.add_argument("--interactive", action="store_true",
                        help="Read the expected remote target without echo; dry run unless --apply is supplied")
    args = parser.parse_args(argv)
    if args.interactive and (args.expected_host or args.expected_database):
        parser.error("--interactive reads target values privately; do not also pass target arguments")
    if not settings.simulation_catalogue_mode:
        parser.error("SIMULATION_CATALOGUE_MODE must be enabled")
    if args.interactive:
        try:
            args.expected_host, args.expected_database = read_private_target()
        except (getpass.GetPassWarning, EOFError, KeyboardInterrupt, ValueError):
            parser.error("Hidden input was unavailable or incomplete; no database operation was performed")
        args.require_remote = True
        os.environ["PGSSLMODE"] = "require"
    has_target = bool(args.expected_host and args.expected_database)
    if bool(args.expected_host) != bool(args.expected_database) or ((args.apply or args.require_remote) and not has_target):
        parser.error("Both --expected-host and --expected-database are required for writes or remote checks")
    if has_target:
        if not settings.database_url:
            parser.error("Configure DATABASE_URL in the environment or backend/.env")
        try:
            validate_target(settings.database_url, args.expected_host, args.expected_database,
                            require_remote=args.require_remote)
        except (SQLAlchemyError, ValueError):
            parser.error("Database target validation failed; check the expected target and TLS settings")
    _, dishes, errors = load_catalog(args.directory, args.format)
    if errors or not dishes:
        for error in errors:
            print(error)
        parser.error("Catalog validation failed or contains no dishes")

    try:
        from app.db.session import SessionLocal
        count = execute_backfill(SessionLocal, dishes, apply=args.apply,
                                 expected_database=args.expected_database, require_remote=args.require_remote)
    except (SQLAlchemyError, ValueError, OSError):
        parser.error("Database operation aborted; check the target and connection settings")
    if args.apply:
        print(f"Updated {count} catalog dishes from NULL to TRUE.")
    else:
        print(f"Dry run: {count} catalog dishes have NULL availability. No changes made.")


if __name__ == "__main__":
    main()
