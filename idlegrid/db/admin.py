"""Manage team members from the coordinator laptop: `python -m idlegrid.db.admin create-user --name Arya`."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from sqlalchemy.exc import IntegrityError

from idlegrid.db.engine import DatabaseUnavailable, get_engine
from idlegrid.db.repositories import nodes, users


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m idlegrid.db.admin", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-user", help="add a team member and print their token once")
    create.add_argument("--name", required=True)
    create.add_argument("--admin", action="store_true", help="may change policies and cancel any job")
    rotate = commands.add_parser("rotate-token", help="replace a lost or leaked token")
    rotate.add_argument("--name", required=True)
    commands.add_parser("list-users")
    commands.add_parser("list-nodes")
    args = parser.parse_args(argv)

    try:
        with get_engine().begin() as conn:
            if args.command == "create-user":
                user_id, token = users.create_user(conn, args.name, args.admin)
                print(f"Created {args.name} ({user_id}). Token, shown only once:\n{token}")
            elif args.command == "rotate-token":
                match = [u for u in users.list_users(conn) if u.display_name == args.name]
                if not match:
                    print(f"No user named {args.name!r}.", file=sys.stderr)
                    return 1
                print(
                    f"New token for {args.name}, shown only once:\n{users.rotate_token(conn, match[0].user_id)}"
                )
            elif args.command == "list-users":
                for user in users.list_users(conn):
                    print(f"{user.user_id}  {user.display_name}{'  (admin)' if user.is_admin else ''}")
            elif args.command == "list-nodes":
                for node in nodes.list_all(conn):
                    print(f"{node.node_id}  {node.hostname}  {node.os}  {node.status.value}")
    except IntegrityError:
        print(f"A user named {args.name!r} already exists.", file=sys.stderr)
        return 1
    except DatabaseUnavailable as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
