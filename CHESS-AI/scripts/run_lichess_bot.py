import contextlib
import getpass

from chess_ai.engine.external import ExternalEngine, find_uci_binary
from chess_ai.platform.lichess_bot import LichessBotService


def main():
    print("=" * 48)
    print("          CHESS-AI | LICHESS BOT")
    print("=" * 48)

    token = getpass.getpass("BOT API token: ").strip()
    if not token:
        print("Token cannot be empty.")
        return

    mode = input(
        "Challenge access [allowlist/public] (allowlist): "
    ).strip().lower() or "allowlist"

    if mode in ("public", "all", "*"):
        confirmation = input(
            "Anyone will be able to challenge this BOT. Type PUBLIC to confirm: "
        ).strip()

        if confirmation != "PUBLIC":
            print("[CANCELLED] Public mode was not confirmed.")
            return

        public_challenges = True
        usernames = set()
        print("[WARNING] PUBLIC MODE enabled.")

    elif mode in ("allowlist", "private"):
        public_challenges = False
        raw = input(
            "Allowed usernames (comma-separated): "
        ).strip()

        usernames = {
            item.strip().lstrip("@").lower()
            for item in raw.split(",")
            if item.strip()
        }

        if not usernames:
            print("[ERROR] At least one allowed username is required.")
            return

    else:
        print("[ERROR] Choose public or allowlist.")
        return

    use_stockfish = input("Use Stockfish? [y/N]: ").strip().lower() in ("y", "yes")
    skill_level = 20
    if use_stockfish:
        try:
            skill_level = int(input("Stockfish skill 0-20 [20]: ").strip() or "20")
        except ValueError:
            print("[ERROR] Skill must be a whole number.")
            return
        if not 0 <= skill_level <= 20:
            print("[ERROR] Skill must be between 0 and 20.")
            return

    try:
        depth = int(input("Search depth [6]: ").strip() or "6")
        time_limit = float(
            input("Max time per move in seconds [1.5]: ").strip() or "1.5"
        )

        if not 1 <= depth <= 30:
            raise ValueError("Depth must be between 1 and 30.")

        if not 0.05 <= time_limit <= 60:
            raise ValueError("Time must be between 0.05 and 60 seconds.")

    except ValueError as exc:
        print("[ERROR]", exc)
        return

    def logger(message, tag="muted"):
        print(f"[{tag.upper()}] {message}", flush=True)

    if use_stockfish:
        binary = find_uci_binary()
        if binary is None:
            print("[ERROR] Stockfish was not found. Set STOCKFISH_PATH.")
            return
        engine_cm = ExternalEngine(binary, hash_mb=256, skill_level=skill_level)
        print(f"[ENGINE] Stockfish, skill {skill_level}")
    else:
        engine_cm = contextlib.nullcontext(None)
        print("[ENGINE] CHESS-AI built-in")

    with engine_cm as external:
        service = LichessBotService(
            token=token,
            allowed_challengers=usernames,
            public_challenges=public_challenges,
            depth=depth,
            time_limit=time_limit,
            on_log=logger,
            external_engine=external,
        )

        print("\nStarting CHESS-AI Bot...")
        print("Press Ctrl+C to stop.\n")

        try:
            service.run()
        except KeyboardInterrupt:
            service.stop()
            print("\nBot stopped.")


if __name__ == "__main__":
    main()
