"""Local operator provisioning. Prints a new token once."""
import argparse
import secrets

from .store import connect, initialize, token_hash


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id")
    parser.add_argument("name")
    parser.add_argument("org")
    parser.add_argument("role", choices=["customer", "relationship_manager", "analyst", "approver", "administrator"])
    args = parser.parse_args()
    initialize()
    token = secrets.token_urlsafe(32)
    with connect() as db:
        db.execute(
            "INSERT INTO users VALUES (?, ?, ?, ?, ?)",
            (args.id, args.name, args.org, args.role, token_hash(token)),
        )
    print(token)


if __name__ == "__main__":
    main()
