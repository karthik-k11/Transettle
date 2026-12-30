import argparse
import getpass
import re
from secrets import compare_digest

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from transettle.core.security import hash_password
from transettle.db.engine import SessionLocal
from transettle.db.models import UserAccount

_USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,63}$")
_MINIMUM_PASSWORD_LENGTH = 12


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create a Transettle simulator account."
    )
    parser.add_argument("username", help="3-64 characters: letters, digits, . _ -")
    args = parser.parse_args()
    username = args.username.strip().lower()
    if _USERNAME_PATTERN.fullmatch(username) is None:
        parser.error("username must be 3-64 lowercase letters, digits, '.', '_' or '-'.")

    password = getpass.getpass("Password (minimum 12 characters): ")
    confirmation = getpass.getpass("Confirm password: ")
    if len(password) < _MINIMUM_PASSWORD_LENGTH:
        parser.error("password must be at least 12 characters.")
    if not compare_digest(password.encode("utf-8"), confirmation.encode("utf-8")):
        parser.error("passwords do not match.")

    try:
        with SessionLocal.begin() as db:
            existing = db.scalar(
                select(UserAccount).where(UserAccount.username == username)
            )
            if existing is not None:
                parser.error("username already exists.")
            db.add(
                UserAccount(
                    username=username,
                    password_hash=hash_password(password),
                )
            )
    except IntegrityError as error:
        constraint_name = getattr(
            getattr(error.orig, "diag", None),
            "constraint_name",
            None,
        )
        if constraint_name != "uq_user_accounts_username":
            raise
        parser.error("username already exists.")

    print(f"Created simulator account '{username}'.")
