"""Run the daily pulse or weekly brief from the command line (V31).

    python -m app.delivery.digest_cli --user-id idan --kind pulse          # dry run
    python -m app.delivery.digest_cli --user-id idan --kind brief --send   # really send

Inside docker compose:
    docker compose exec backend python -m app.delivery.digest_cli --user-id idan --kind pulse

A dry run prints the message (as it would look in Telegram, without the HTML
tags) plus the computed facts, and sends/saves nothing. --send delivers to the
user's enabled channels and saves the snapshot the next pulse diffs against;
it does not touch last_sent_at, so the scheduled send still goes out.
"""

import argparse
import asyncio
import json
import sys


async def _main(args) -> int:
    from app.delivery.digest_dispatcher import DigestError, run_digest
    from app.graph.persistence.store import close_store, open_store

    try:
        open_store()  # memories for the personal line; the pulse works without
    except Exception as exc:  # noqa: BLE001
        print(f"(memory store unavailable: {exc})", file=sys.stderr)
    try:
        result = await run_digest(args.user_id, args.kind, send=args.send)
    except DigestError as exc:
        print(f"Nothing to send: {exc}", file=sys.stderr)
        return 1
    finally:
        try:
            close_store()
        except Exception:  # noqa: BLE001
            pass
    print(result["text"])
    print("\n---")
    if result.get("channels") is not None:
        print("channels:", json.dumps(result.get("channels"), ensure_ascii=False))
    if result.get("guardrail_problems"):
        print("number check dropped:", result["guardrail_problems"])
    if result.get("llm_error"):
        print("LLM error (sent without the 'why' lines):", result["llm_error"])
    print("usage:", json.dumps(result.get("usage"), ensure_ascii=False))
    if args.facts:
        print(json.dumps(result["facts"], ensure_ascii=False, indent=2, default=str))
    return 0


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--user-id", required=True)
    p.add_argument("--kind", choices=["pulse", "brief", "monthly"], default="pulse")
    p.add_argument("--send", action="store_true", help="really send (default: dry run)")
    p.add_argument("--facts", action="store_true", help="also print the computed facts")
    args = p.parse_args()
    raise SystemExit(asyncio.run(_main(args)))


if __name__ == "__main__":
    main()
