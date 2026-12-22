"""
Create a login, or set a new password, from the command line (V54).

There is no sign-up page, so on the server every login is made with this:

    kubectl -n portfoliopilot exec -it deploy/backend -- \\
        python -m app.tools.create_user --id idan --name "Idan" --email you@example.com

(locally: docker compose exec backend python -m app.tools.create_user ...)

It asks for the password twice (nothing is echoed, nothing lands in shell
history). To set a new password for an existing login:

    ... python -m app.tools.create_user --id idan --reset-password

For scripts, --password-stdin reads one line from stdin instead of asking.

The email is stored in lower case; login matches it case-insensitively.
Joining a household (e.g. Ravid joining Idan's) is done in the app afterwards,
with the invite code from the household page.
"""

import argparse
import getpass
import re
import sys

import bcrypt

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_BYTES = 72  # bcrypt ignores anything past 72 bytes
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class UserInputError(ValueError):
    """Bad command-line input; printed to the operator, exit code 2."""


def check_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise UserInputError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise UserInputError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes.")
    return password


def hash_password(password: str) -> str:
    return bcrypt.hashpw(check_password(password).encode("utf-8"), bcrypt.gensalt()).decode()


def normalize_email(email: str) -> str:
    email = email.strip().lower()
    if not _EMAIL_RE.match(email):
        raise UserInputError(f"Not an email address: {email!r}")
    return email


def check_user_id(user_id: str) -> str:
    if not _ID_RE.match(user_id):
        raise UserInputError(
            "--id must be 2-32 chars: lower-case letters, digits, '-' or '_' (e.g. idan, ravid)."
        )
    return user_id


def read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("Password: ")
    if getpass.getpass("Repeat password: ") != first:
        raise UserInputError("The two passwords don't match.")
    return first


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Create a PortfolioPilot login or reset its password.")
    p.add_argument("--id", required=True, help="user id, e.g. idan")
    p.add_argument("--name", help="display name (new users)")
    p.add_argument("--email", help="login email (new users)")
    p.add_argument("--risk", default="balanced", choices=["conservative", "balanced", "aggressive"])
    p.add_argument("--language", default="he", choices=["he", "en"])
    p.add_argument("--reset-password", action="store_true", help="set a new password for an existing user")
    p.add_argument("--password-stdin", action="store_true", help="read the password from stdin")
    return p.parse_args(argv)


def run(args: argparse.Namespace) -> str:
    # Imported here so --help and the input checks work without a database.
    from sqlalchemy import func

    import app.db.models  # noqa: F401  (registers the tables)
    from app.db.base import SessionLocal
    from app.db.models import User

    user_id = check_user_id(args.id)
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if args.reset_password:
            if user is None:
                raise UserInputError(f"No user with id {user_id!r}.")
            user.hashed_password = hash_password(read_password(args.password_stdin))
            db.commit()
            return f"New password set for {user_id}."

        if user is not None:
            raise UserInputError(f"User {user_id!r} already exists. Use --reset-password to change the password.")
        if not args.email or not args.name:
            raise UserInputError("--name and --email are required for a new user.")
        email = normalize_email(args.email)
        taken = db.query(User).filter(func.lower(User.email) == email).first()
        if taken is not None:
            raise UserInputError(f"Email {email} already belongs to user {taken.id!r}.")
        hashed = hash_password(read_password(args.password_stdin))
        db.add(
            User(
                id=user_id,
                name=args.name.strip(),
                email=email,
                hashed_password=hashed,
                risk_profile=args.risk,
                language=args.language,
            )
        )
        db.commit()
        return f"Created user {user_id} ({email}). They can sign in now."


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        print(run(args))
    except UserInputError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
