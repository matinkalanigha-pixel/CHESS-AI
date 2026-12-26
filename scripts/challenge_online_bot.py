#!/usr/bin/env python3
"""Challenge the strongest currently-online Lichess BOTs by Blitz rating.

Uses the official Lichess Bot API and the CHESS-AI engine. Only casual,
standard-chess challenges are created. The API token is entered locally
through getpass and is never written to disk by this script.
"""
from __future__ import annotations

import getpass
import json
import queue
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass
from typing import Any

from chess_ai.platform.lichess_bot import LichessBotService

BASE_URL = "https://lichess.org"
USER_AGENT = "CHESS-AI-Hard-Bot-Challenger/1.0"


class APIError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass(frozen=True)
class BotCandidate:
    username: str
    blitz_rating: int
    blitz_games: int
    rating_deviation: int
    provisional: bool


def request_json(
    token: str,
    method: str,
    path: str,
    data: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> Any:
    body = urllib.parse.urlencode(data).encode("utf-8") if data is not None else None
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    if body is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    req = urllib.request.Request(BASE_URL + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            if not raw.strip():
                return {}
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                # /api/bot/online is newline-delimited JSON (NDJSON).
                records = []
                for line_number, line in enumerate(raw.splitlines(), 1):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        records.append(json.loads(line))
                    except json.JSONDecodeError as exc:
                        raise RuntimeError(
                            f"Invalid Lichess NDJSON at line {line_number}: {exc}"
                        ) from exc
                if records:
                    return records
                raise RuntimeError("Lichess returned an empty or invalid response.")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace").strip()
        message = raw or str(exc)
        if raw:
            try:
                payload = json.loads(raw)
                if isinstance(payload, dict):
                    message = str(payload.get("error") or payload.get("message") or raw)
            except json.JSONDecodeError:
                message = raw[:500]
        raise APIError(exc.code, message) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error: {exc.reason}") from exc


class EventStream:
    """Consumes the BOT account event stream until a chosen opponent starts."""

    def __init__(self, token: str):
        self.token = token
        self.events: queue.Queue[dict[str, Any] | Exception] = queue.Queue()
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def _run(self) -> None:
        req = urllib.request.Request(
            BASE_URL + "/api/stream/event",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/x-ndjson",
                "User-Agent": USER_AGENT,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=3600) as response:
                while not self.stop_event.is_set():
                    line = response.readline()
                    if not line:
                        if not self.stop_event.is_set():
                            self.events.put(RuntimeError("Lichess event stream closed."))
                        return
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        event = json.loads(line.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        continue
                    if isinstance(event, dict):
                        self.events.put(event)
        except Exception as exc:
            if not self.stop_event.is_set():
                self.events.put(exc)

    def next_game_start(self, opponent: str, timeout: float) -> dict[str, Any] | None:
        deadline = time.monotonic() + timeout
        wanted = opponent.lower()
        while time.monotonic() < deadline and not self.stop_event.is_set():
            try:
                item = self.events.get(timeout=min(1.0, max(0.1, deadline - time.monotonic())))
            except queue.Empty:
                continue
            if isinstance(item, Exception):
                print(f"[STREAM WARNING] {item}")
                continue
            if item.get("type") != "gameStart":
                continue

            game = item.get("game") or {}
            names: set[str] = set()
            players = game.get("players") or {}
            for side in ("white", "black"):
                player = players.get(side) or {}
                user = player.get("user") or {}
                name = user.get("name") or user.get("id")
                if name:
                    names.add(str(name).lower())
            direct = game.get("opponent") or {}
            direct_name = direct.get("username") or direct.get("name") or direct.get("id")
            if direct_name:
                names.add(str(direct_name).lower())
            if names and wanted not in names:
                continue
            if game.get("id"):
                return game
        return None

    def close(self) -> None:
        self.stop_event.set()
        self.token = ""


def open_lichess_page(url: str, label: str) -> None:
    """Open a public challenge/game page in the default browser."""
    try:
        opened = webbrowser.open(url, new=2, autoraise=True)
        if opened:
            print(f"[BROWSER] Opened {label}: {url}")
        else:
            print(f"[BROWSER] Could not launch a browser automatically. Open: {url}")
    except webbrowser.Error as exc:
        print(f"[BROWSER] Could not open {label}: {exc}")
        print(f"[BROWSER] Open manually: {url}")


def parse_online_bots(payload: Any, own_username: str) -> list[BotCandidate]:
    """Extract rated Blitz BOTs and rank them strongest-first."""
    if isinstance(payload, dict):
        records = payload.get("users", payload.get("bots", []))
    else:
        records = payload
    if not isinstance(records, list):
        raise RuntimeError("Unexpected online-bots response; expected a list of users.")

    own = own_username.strip().lower()
    candidates: list[BotCandidate] = []
    seen: set[str] = {own}
    for item in records:
        if not isinstance(item, dict):
            continue
        username = str(item.get("username") or item.get("id") or "").strip()
        if not username or username.lower() in seen:
            continue
        seen.add(username.lower())

        title = str(item.get("title") or "").upper()
        if title and title != "BOT":
            continue
        perfs = item.get("perfs") or {}
        blitz = perfs.get("blitz") or {}
        try:
            rating = int(blitz.get("rating"))
            games = int(blitz.get("games", 0))
            rd = int(blitz.get("rd", 999))
        except (TypeError, ValueError):
            continue
        provisional = bool(blitz.get("prov", False))
        if rating <= 0 or games < 10:
            continue
        candidates.append(BotCandidate(username, rating, games, rd, provisional))

    # Established ratings first, then provisional ratings; higher rating wins.
    candidates.sort(key=lambda bot: (bot.provisional, -bot.blitz_rating, bot.rating_deviation))
    return candidates


def fetch_online_bots(token: str, own_username: str) -> list[BotCandidate]:
    # The official endpoint currently permits up to 512 online bots per request.
    payload = request_json(token, "GET", "/api/bot/online?nb=512")
    return parse_online_bots(payload, own_username)


def create_challenge(token: str, opponent: str) -> str:
    payload = request_json(
        token,
        "POST",
        f"/api/challenge/{urllib.parse.quote(opponent, safe='')}",
        {
            "rated": "false",
            "clock.limit": "300",       # 5 minutes
            "clock.increment": "3",     # +3 seconds per move
            "color": "random",
            "variant": "standard",
        },
    )
    challenge = payload.get("challenge") if isinstance(payload, dict) else None
    challenge = challenge if isinstance(challenge, dict) else payload
    challenge_id = challenge.get("id") if isinstance(challenge, dict) else None
    if not challenge_id:
        raise RuntimeError(f"Lichess did not return a challenge ID: {payload}")
    return str(challenge_id)


def cancel_challenge(token: str, challenge_id: str) -> None:
    try:
        request_json(token, "POST", f"/api/challenge/{challenge_id}/cancel")
    except Exception as exc:
        print(f"[NOTICE] Could not cancel pending challenge: {exc}")


def read_int(prompt: str, default: int, minimum: int, maximum: int) -> int:
    raw = input(f"{prompt} [{default}]: ").strip()
    value = int(raw) if raw else default
    if not minimum <= value <= maximum:
        raise ValueError(f"Enter a value between {minimum} and {maximum}.")
    return value


def read_float(prompt: str, default: float, minimum: float, maximum: float) -> float:
    raw = input(f"{prompt} [{default}]: ").strip()
    value = float(raw) if raw else default
    if not minimum <= value <= maximum:
        raise ValueError(f"Enter a value between {minimum} and {maximum}.")
    return value


def main() -> int:
    print("=" * 64)
    print("             CHESS-AI | HARD BOT CHALLENGER")
    print("=" * 64)
    token = getpass.getpass("BOT API token (hidden): ").strip()
    if not token:
        print("[ERROR] Token cannot be empty.")
        return 1

    stream: EventStream | None = None
    service: LichessBotService | None = None
    try:
        account = request_json(token, "GET", "/api/account")
        username = str(account.get("username") or "").strip()
        title = account.get("title") or ""
        titles = account.get("titles") or []
        if isinstance(titles, str):
            titles = [titles]
        if str(title).upper() != "BOT" and "BOT" not in [str(t).upper() for t in titles]:
            print("[ERROR] This feature requires a dedicated Lichess BOT account.")
            return 1
        print(f"[SUCCESS] Authenticated as BOT {username}.")

        bots = fetch_online_bots(token, username)
        if not bots:
            print("[ERROR] No online bots with an established Blitz rating were found.")
            print("[INFO] Try again later when more BOT accounts are online.")
            return 1

        print("\n========== STRONGEST ONLINE BOT CANDIDATES ==========")
        for index, bot in enumerate(bots[:20], 1):
            provisional_mark = " (provisional)" if bot.provisional else ""
            print(
                f"{index:2}. {bot.username:<24} "
                f"Blitz {bot.blitz_rating:4d} | games {bot.blitz_games:4d}"
                f" | RD {bot.rating_deviation:3d}{provisional_mark}"
            )

        minimum_rating = read_int("Minimum Blitz rating", 1800, 0, 4000)
        eligible = [bot for bot in bots if bot.blitz_rating >= minimum_rating and not bot.provisional]
        if not eligible:
            best = bots[0]
            print(
                f"[WARNING] No established online BOT meets {minimum_rating}. "
                f"Strongest candidate is {best.username} at {best.blitz_rating}."
            )
            use_best = input("Challenge the strongest available candidate anyway? [y/N]: ").strip().lower()
            if use_best not in {"y", "yes"}:
                return 0
            eligible = [best]

        print(f"\n[INFO] {len(eligible)} eligible BOTs meet the selected rating threshold.")
        games_target = read_int("Maximum completed games this session", 3, 1, 10)
        depth = read_int("Search depth cap", 6, 1, 30)
        time_limit = read_float("Engine time per move in seconds", 2.0, 0.25, 20.0)
        wait_timeout = read_int("Wait for each opponent (seconds)", 120, 15, 600)

        selected = eligible[: max(games_target, min(10, len(eligible)))]
        print("\n[INFO] Casual Standard 5+3 challenges; no rated games.")
        print("[INFO] Candidates are attempted from highest Blitz rating downward.")
        print("[INFO] Each opponent is challenged at most once in this session.")
        print("[INFO] Press Ctrl+C to stop safely.\n")

        stream = EventStream(token)
        stream.start()
        service = LichessBotService(
            token,
            allowed_challengers={bot.username for bot in selected},
            public_challenges=False,
            depth=depth,
            time_limit=time_limit,
            on_log=lambda message, tag="muted": print(f"[{str(tag).upper()}] {message}"),
        )

        completed = 0
        attempted = 0
        skipped: list[tuple[str, str]] = []
        try:
            for opponent in selected:
                if completed >= games_target:
                    break
                attempted += 1
                print(
                    f"\n========== GAME {completed + 1}/{games_target} | "
                    f"{opponent.username} ({opponent.blitz_rating}) =========="
                )
                try:
                    challenge_id = create_challenge(token, opponent.username)
                    print(f"[SENT] Challenge created: {challenge_id}")
                    challenge_url = f"{BASE_URL}/{challenge_id}"
                    print(f"[LINK] Pending challenge: {challenge_url}")
                    open_lichess_page(challenge_url, "pending challenge")
                except APIError as exc:
                    if exc.status == 429:
                        print("[RATE LIMIT] Lichess requested a pause; waiting 60 seconds.")
                        time.sleep(60)
                    print(f"[SKIP] Challenge rejected (HTTP {exc.status}): {exc.message}")
                    skipped.append((opponent.username, exc.message))
                    continue
                except Exception as exc:
                    print(f"[SKIP] Could not challenge {opponent.username}: {exc}")
                    skipped.append((opponent.username, str(exc)))
                    continue

                print(f"[WAIT] Waiting up to {wait_timeout}s for {opponent.username}...")
                game = stream.next_game_start(opponent.username, wait_timeout)
                if game is None:
                    cancel_challenge(token, challenge_id)
                    print(f"[TIMEOUT] {opponent.username} did not accept in time; moving on.")
                    skipped.append((opponent.username, "No matching gameStart event before timeout"))
                    continue

                game_id = str(game["id"])
                game_url = f"{BASE_URL}/{game_id}"
                print(f"[GAME STARTED] {game_url}")
                open_lichess_page(game_url, "live game board")
                print("[ENGINE] CHESS-AI is playing...")
                service._handle_game_start(game)
                completed += 1
                print(f"[GAME FINISHED] {game_id}")
                time.sleep(2)

        except KeyboardInterrupt:
            print("\n[STOP] Interrupted by user.")

        print("\n" + "=" * 64)
        print("                    MATCH SUMMARY")
        print("=" * 64)
        print(f"Online BOTs with Blitz rating: {len(bots)}")
        print(f"Eligible by rating            : {len(eligible)}")
        print(f"Challenges attempted           : {attempted}")
        print(f"Games completed                : {completed}")
        print(f"Opponents skipped              : {len(skipped)}")
        if skipped:
            print("\nSkipped opponents:")
            for name, reason in skipped:
                print(f" - {name}: {reason.replace(chr(10), ' ')[:160]}")
        print("\n[NOTE] Blitz ratings are matchmaking estimates, not a guarantee of engine strength.")
        print("[NOTE] Post-game analysis records results; it does not automatically train the live evaluator.")
        return 0

    except (ValueError, RuntimeError, APIError) as exc:
        print(f"\n[ERROR] {exc}")
        return 1
    finally:
        if stream is not None:
            stream.close()
        if service is not None:
            service.stop()
            clear_token = getattr(service.client, "clear_token", None)
            if callable(clear_token):
                clear_token()
        token = ""


if __name__ == "__main__":
    raise SystemExit(main())
