"""Explicit local operator CLI; never exposed as a player-accessible HTTP route."""
import argparse

from fastapi import HTTPException
from sqlalchemy import select

from app.admin.service import audit
from app.database import sessions
from app.models import Account
from app.worlds.schemas import CreateWorld
from app.worlds.service import create_world


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    grant = sub.add_parser("grant-role")
    grant.add_argument("email")
    grant.add_argument("--reason", required=True)
    world = sub.add_parser("create-world")
    world.add_argument("--actor", required=True)
    world.add_argument("--name", required=True)
    world.add_argument("--mode", choices=["public", "development"], default="development")
    world.add_argument("--speed", choices=[1, 5, 10], type=int, default=1)
    world.add_argument("--reason", required=True)
    world.add_argument("--seed", help="Repeat a development scenario with the same map seed")
    world.add_argument("--manual-clock", action="store_true", help="Advance development time only by GM command")
    world.add_argument("--season-days", type=int, choices=range(90, 181), metavar="90–180",
                       help="Season length in simulation days for development or multiplayer-1")
    world.add_argument("--ruleset", choices=["foundation-1", "survival-1", "military-1", "exploration-1", "frontier-1", "raids-1", "expeditions-1", "outposts-1", "research-1", "research-2", "research-3", "factions-1", "research-posts-1", "commanders-1", "equipment-1", "special-commanders-1", "building-research-1", "civic-progression-1", "market-1", "rail-1", "field-supply-1", "friendly-supply-1", "diplomacy-1", "city-combat-1", "commander-capture-1", "interception-1", "support-1", "alliance-1", "multiplayer-1"], default="civic-progression-1")
    args = parser.parse_args()
    if args.command == "create-world" and args.mode != "development" and (args.manual_clock or args.seed is not None):
        parser.error("--seed and --manual-clock require a development world")
    if args.command == "create-world" and args.ruleset in {"support-1", "alliance-1"} and args.mode != "development":
        parser.error(f"{args.ruleset} requires a development world")
    if (args.command == "create-world" and args.season_days is not None
            and args.mode != "development" and args.ruleset != "multiplayer-1"):
        parser.error("Public seasons require multiplayer-1")
    if not 8 <= len(args.reason) <= 300:
        parser.error("A reason of 8–300 characters is required")
    with sessions.begin() as db:
        email = args.email if args.command == "grant-role" else args.actor
        actor = db.scalar(select(Account).where(Account.email == email.lower())
                           .with_for_update(key_share=True))
        if actor is None:
            parser.error("Register the operator account before bootstrapping")
        if args.command == "grant-role":
            if not actor.is_admin:
                actor.is_admin = True
                audit(db, actor.id, None, "operator_role_bootstrapped", args.reason,
                       {"method": "local_operator_cli", "account_id": str(actor.id)})
            print("Operator role ready; log in again to refresh the interface")
        else:
            body = CreateWorld(name=args.name, mode=args.mode, speed=args.speed,
                               reason=args.reason, ruleset=args.ruleset, seed=args.seed,
                               manual_clock=args.manual_clock, season_days=args.season_days)
            try:
                result = create_world(db, actor.id, body)
            except HTTPException as error:
                if error.detail != "catalog_unavailable":
                    raise
                parser.error("Cannot load the selected ruleset. Check the catalog file and CATALOG_PATH.")
            print(result.model_dump_json())


if __name__ == "__main__":
    main()
