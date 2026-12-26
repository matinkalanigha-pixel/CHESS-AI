"""Official Lichess Bot API bridge for CHESS-AI.

This module is deliberately limited to a dedicated Lichess BOT account.
It accepts only casual standard challenges from an explicit username allowlist.
No browser automation, scraping, or GUI clicking is used.

Only Python standard-library networking plus the project's existing
python-chess dependency are required.
"""

from __future__ import annotations

import json
import socket
import time
from typing import Any, Callable, Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

import chess

from chess_ai.engine.search import SearchEngine, SearchResult
from chess_ai.engine.time_manager import allocate_time, clock_seconds
from chess_ai.engine.guard import pick_safe_move
from chess_ai.learning.opponent_weakness import OpponentWeaknessTracker


BASE_URL = "https://lichess.org"
USER_AGENT = "CHESS-AI-Local-Bot/1.0 (personal chess engine)"


class LichessAPIError(RuntimeError):
    """Raised for an HTTP/API error from Lichess."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class LichessBotClient:
    """Small dependency-free client for the official Lichess Bot API."""

    def __init__(self, token: str, base_url: str = BASE_URL) -> None:
        token = token.strip()
        if not token:
            raise ValueError("Lichess API token is empty.")
        self._token = token
        self.base_url = base_url.rstrip("/")

    def clear_token(self) -> None:
        """Drop the in-memory token reference after disconnecting."""
        self._token = ""

    def _request(
        self,
        method: str,
        path: str,
        *,
        data: bytes | None = None,
        accept: str = "application/json",
        timeout: float = 25.0,
    ) -> Any:
        if not self._token:
            raise LichessAPIError("No Lichess token is available.")

        request = Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Accept": accept,
                "User-Agent": USER_AGENT,
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                raw = response.read()
                if not raw:
                    return {}
                content_type = response.headers.get("Content-Type", "")
                if "json" in content_type or raw.lstrip().startswith(b"{"):
                    return json.loads(raw.decode("utf-8"))
                return raw.decode("utf-8", errors="replace")
        except HTTPError as exc:
            body = exc.read(1000).decode("utf-8", errors="replace").strip()
            if exc.code == 401:
                reason = "Lichess rejected the token. Check that it belongs to the BOT account and has bot:play permission."
            elif exc.code == 403:
                reason = "Lichess denied this action. The account may not be a BOT account or the token may lack bot:play permission."
            elif exc.code == 429:
                reason = "Lichess rate limit reached; pause API requests for 60 seconds."
            else:
                reason = f"Lichess HTTP error {exc.code}."
            if body:
                reason += f" Server response: {body[:300]}"
            raise LichessAPIError(reason, status=exc.code) from exc
        except (URLError, TimeoutError, socket.timeout, OSError) as exc:
            raise LichessAPIError(f"Could not reach Lichess: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise LichessAPIError("Lichess returned an unreadable JSON response.") from exc

    def get_account(self) -> dict[str, Any]:
        result = self._request("GET", "/api/account")
        if not isinstance(result, dict):
            raise LichessAPIError("Unexpected account response from Lichess.")
        return result

    def accept_challenge(self, challenge_id: str) -> None:
        safe_id = quote(challenge_id, safe="")
        self._request("POST", f"/api/challenge/{safe_id}/accept", data=b"")

    def submit_move(self, game_id: str, move_uci: str) -> None:
        safe_game = quote(game_id, safe="")
        safe_move = quote(move_uci, safe="")
        self._request(
            "POST",
            f"/api/bot/game/{safe_game}/move/{safe_move}",
            data=b"",
        )

    def stream(self, path: str, stop_event: Any) -> Iterator[dict[str, Any]]:
        """Yield NDJSON events; a short timeout permits responsive stopping."""
        if not self._token:
            raise LichessAPIError("No Lichess token is available.")
        request = Request(
            self.base_url + path,
            method="GET",
            headers={
                "Authorization": f"Bearer {self._token}",
                "Accept": "application/x-ndjson",
                "User-Agent": USER_AGENT,
            },
        )
        try:
            with urlopen(request, timeout=20.0) as response:
                while not stop_event.is_set():
                    line = response.readline()
                    if not line:
                        break
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        value = json.loads(line.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        continue
                    if isinstance(value, dict):
                        yield value
        except HTTPError as exc:
            body = exc.read(1000).decode("utf-8", errors="replace").strip()
            message = f"Lichess stream HTTP error {exc.code}."
            if body:
                message += f" {body[:300]}"
            raise LichessAPIError(message, status=exc.code) from exc
        except (URLError, TimeoutError, socket.timeout, OSError) as exc:
            if not stop_event.is_set():
                raise LichessAPIError(f"Lichess stream disconnected: {exc}") from exc


class LichessBotService:
    """Runs one BOT account, accepting allowlisted casual standard challenges."""

    def __init__(
        self,
        token: str,
        allowed_challengers: set[str] | None = None,
        *,
        public_challenges: bool = False,
        depth: int = 6,
        time_limit: float = 1.5,
        on_log: Callable[[str, str], None] | None = None,
        stop_event: Any | None = None,
        client: LichessBotClient | None = None,
        external_engine: Any | None = None,
    ) -> None:
        names = {
            str(name).strip().lstrip("@").lower()
            for name in (allowed_challengers or set())
            if str(name).strip()
        }
        if not names and not public_challenges:
            raise ValueError(
                "Provide allowed challengers or enable public_challenges."
            )
        if not 1 <= depth <= 30:
            raise ValueError("Depth must be between 1 and 30.")
        if not 0.05 <= time_limit <= 60:
            raise ValueError("Time limit must be between 0.05 and 60 seconds.")

        import threading

        self.allowed_challengers = names
        self.public_challenges = public_challenges
        self.depth = depth
        self.time_limit = time_limit
        self.on_log = on_log or (lambda _message, _tag="muted": None)
        self.stop_event = stop_event or threading.Event()
        self.client = client or LichessBotClient(token)
        self.external_engine = external_engine
        self._weakness: dict[str, OpponentWeaknessTracker] = {}
        self._weakness_seen: set[tuple[str, int]] = set()
        self.bot_id = ""
        self.bot_username = ""
        self._active_game = False
        self._pending_game_start = False
        self._pending_since = 0.0
        self._search_engine: SearchEngine | None = None
        self._search_session: tuple[str, str] | None = None

    def log(self, message: str, tag: str = "muted") -> None:
        self.on_log(message, tag)

    def stop(self) -> None:
        self.stop_event.set()

    @staticmethod
    def challenge_is_acceptable(
        challenge: dict[str, Any],
        bot_id: str,
        allowed_challengers: set[str] | None,
        public_challenges: bool = False,
    ) -> tuple[bool, str]:
        challenger = challenge.get("challenger") or {}
        challenger_id = str(challenger.get("id") or "").lower()
        challenger_name = str(challenger.get("name") or challenger.get("username") or "").lower()
        if not challenger_id or challenger_id == bot_id.lower():
            return False, "Challenge does not come from another player."
        allowed = {
            str(name).strip().lstrip("@").lower()
            for name in (allowed_challengers or set())
        }

        if not public_challenges:
            if challenger_id not in allowed and challenger_name not in allowed:
                return False, "Challenger is not on the allowlist."
        if challenge.get("rated") is not False:
            return False, "Only casual (unrated) challenges are accepted."
        variant = challenge.get("variant") or {}
        if str(variant.get("key", "standard")).lower() != "standard":
            return False, "Only standard chess is supported."
        if challenge.get("speed") == "ultraBullet":
            return False, "UltraBullet challenges are not accepted."
        return True, "Accepted challenge policy."

    @staticmethod
    def _board_from_game(full: dict[str, Any], state: dict[str, Any]) -> chess.Board:
        variant = full.get("variant") or {}
        if str(variant.get("key", "standard")).lower() != "standard":
            raise LichessAPIError("This game is not standard chess; refusing to process it.")

        initial_fen = full.get("initialFen") or "startpos"
        try:
            board = chess.Board() if initial_fen == "startpos" else chess.Board(initial_fen)
        except ValueError as exc:
            raise LichessAPIError(f"Invalid initial position from Lichess: {exc}") from exc
        if board.status() != chess.STATUS_VALID:
            raise LichessAPIError("Lichess supplied an invalid starting position.")

        moves_text = str(state.get("moves") or "").strip()
        moves = moves_text.split() if moves_text else []
        try:
            for uci in moves:
                move = chess.Move.from_uci(uci)
                if move not in board.legal_moves:
                    raise LichessAPIError(f"Lichess move sequence contains an illegal move: {uci}")
                board.push(move)
        except ValueError as exc:
            raise LichessAPIError(f"Could not parse a move from Lichess: {exc}") from exc
        return board

    def _handle_challenge(self, challenge: dict[str, Any]) -> None:
        challenge_id = str(challenge.get("id") or "")
        acceptable, reason = self.challenge_is_acceptable(
            challenge,
            self.bot_id,
            self.allowed_challengers,
            self.public_challenges,
        )
        challenger = challenge.get("challenger") or {}
        name = str(challenger.get("name") or challenger.get("id") or "unknown")
        if not acceptable:
            self.log(f"Challenge from {name} skipped: {reason}")
            return
        if self._active_game or self._pending_game_start:
            self.log(f"Challenge from {name} skipped: a game is already active or starting.")
            return
        if not challenge_id:
            self.log("Received a challenge without an ID; ignored.", "error")
            return
        self.log(f"Accepting casual standard challenge from {name}…", "success")
        self.client.accept_challenge(challenge_id)
        self._pending_game_start = True
        self._pending_since = time.monotonic()
        self.log("Challenge accepted. Waiting for gameStart event…", "success")

    def _handle_game_start(self, game: dict[str, Any]) -> None:
        game_id = str(game.get("id") or "")
        if not game_id:
            self.log("Lichess sent a gameStart event without a game ID.", "error")
            return
        if self._active_game:
            self.log(f"Another gameStart ({game_id}) arrived while a game is active; ignored.", "error")
            return
        self._pending_game_start = False
        self._active_game = True
        try:
            self.log(f"Online game started: https://lichess.org/{game_id}", "success")
            self._play_game(game_id)
        finally:
            self._active_game = False
            self._pending_game_start = False

    def _play_game(self, game_id: str) -> None:
        full: dict[str, Any] | None = None
        bot_color: chess.Color | None = None
        last_acted_moves: tuple[str, ...] | None = None
        game_path = f"/api/bot/game/stream/{quote(game_id, safe='')}"

        # Reopen the game stream after quiet-connection timeouts or temporary
        # network drops. Lichess sends gameFull with the current state again.
        while not self.stop_event.is_set():
            try:
                game_stream = self.client.stream(game_path, self.stop_event)
                try:
                    for event in game_stream:
                        if self.stop_event.is_set():
                            return
                        event_type = event.get("type")

                        if event_type == "gameFull":
                            full = event
                            if str((full.get("variant") or {}).get("key", "standard")).lower() != "standard":
                                self.log("Unsupported game variant; stopping this game.", "error")
                                return
                            white_id = str((full.get("white") or {}).get("id") or "").lower()
                            black_id = str((full.get("black") or {}).get("id") or "").lower()
                            if white_id == self.bot_id.lower():
                                bot_color = chess.WHITE
                            elif black_id == self.bot_id.lower():
                                bot_color = chess.BLACK
                            else:
                                self.log("This game does not include the authenticated BOT account.", "error")
                                return

                            initial_state = full.get("state")
                            if isinstance(initial_state, dict):
                                self._record_opponent_history(
                                    game_id, full, initial_state
                                )
                                moves_value = str(initial_state.get("moves") or "").strip()
                                moves_tuple = tuple(moves_value.split()) if moves_value else tuple()
                                if initial_state.get("status") not in (None, "started"):
                                    self._analyze_finished_game(
                                        game_id, full, initial_state, bot_color
                                    )
                                    self.log(
                                        f"Game finished: status={initial_state.get('status')} winner={initial_state.get('winner')}",
                                        "success",
                                    )
                                    return
                                if moves_tuple != last_acted_moves:
                                    self._process_game_state(
                                        game_id, full, initial_state, bot_color, last_acted_moves
                                    )
                                    last_acted_moves = moves_tuple

                        elif event_type == "gameState" and full is not None and bot_color is not None:
                            state = event
                            self._record_opponent_history(game_id, full, state)
                            if state.get("status") not in (None, "started"):
                                self._analyze_finished_game(
                                    game_id, full, state, bot_color
                                )
                                self.log(
                                    f"Game finished: status={state.get('status')} winner={state.get('winner')}",
                                    "success",
                                )
                                return
                            moves_value = str(state.get("moves") or "").strip()
                            moves_tuple = tuple(moves_value.split()) if moves_value else tuple()
                            if moves_tuple == last_acted_moves:
                                continue
                            self._process_game_state(
                                game_id, full, state, bot_color, last_acted_moves
                            )
                            last_acted_moves = moves_tuple

                finally:
                    close_stream = getattr(game_stream, "close", None)
                    if callable(close_stream):
                        close_stream()

                if not self.stop_event.is_set():
                    # A clean end of stream without a terminal gameState can
                    # happen during reconnects; ask Lichess for the current state again.
                    self.stop_event.wait(1.0)

            except LichessAPIError as exc:
                if self.stop_event.is_set():
                    break
                if exc.status == 429:
                    self.log("Game stream rate limited; waiting 60 seconds before reconnecting.", "error")
                    self.stop_event.wait(60.0)
                else:
                    self.log(f"Game stream interrupted; reconnecting: {exc}", "muted")
                    self.stop_event.wait(2.0)

        if self.stop_event.is_set():
            self.log("Stopped current online game stream by user request.", "muted")

    def _track_opponent_move(
        self,
        game_id: str,
        board: chess.Board,
        state: dict[str, Any],
        bot_color: chess.Color,
    ) -> None:
        """Record the opponent's last move once per ply, when time allows."""
        if not board.move_stack:
            return
        ply = len(board.move_stack)
        if (game_id, ply) in self._weakness_seen:
            return
        self._weakness_seen.add((game_id, ply))
        last_move = board.peek()
        clock = clock_seconds(state, bot_color == chess.WHITE)
        tracker = self._weakness.setdefault(game_id, OpponentWeaknessTracker())
        if not tracker.clock_allows(clock[0] if clock else None):
            return
        before = board.copy(stack=True)
        before.pop()
        verdict = tracker.analyse(before, last_move)
        if verdict is not None and verdict.category != "ok":
            self.log(
                f"Opponent {verdict.category}: {before.san(last_move)} "
                f"(loss ~{verdict.loss} cp, {verdict.phase})",
                "muted",
            )

    def _analyze_finished_game(
        self,
        game_id: str,
        full: dict[str, Any],
        state: dict[str, Any],
        bot_color: chess.Color,
    ) -> None:
        """Run local self-analysis once after a game has finished."""
        try:
            from chess_ai.learning.self_analysis import SelfGameAnalyzer

            moves_text = str(state.get("moves") or "").strip()
            moves = moves_text.split() if moves_text else []

            analyzer = SelfGameAnalyzer()
            result = analyzer.analyze_game(
                game_id=game_id,
                initial_fen=full.get("initialFen") or "startpos",
                moves_uci=moves,
                bot_color=bot_color,
            )

            if result["already_analyzed"]:
                self.log("Self-analysis already completed for this game.", "muted")
                return

            self.log(
                "Self-analysis completed: "
                f"{result['analyzed_moves']} own moves; "
                f"categories={result['categories']}",
                "success",
            )

        except Exception as exc:
            self.log(
                f"Self-analysis skipped: {type(exc).__name__}: {exc}",
                "muted",
            )

    def _record_opponent_history(
        self,
        game_id: str,
        full: dict[str, Any],
        state: dict[str, Any],
    ) -> None:
        """Record opponent moves and prediction accuracy for this game."""
        try:
            from chess_ai.learning import OpponentGameRecorder

            white = full.get("white") or {}
            black = full.get("black") or {}

            white_id = str(white.get("id") or "").lower()
            black_id = str(black.get("id") or "").lower()

            if white_id == self.bot_id.lower():
                opponent = black
                opponent_color = chess.BLACK
            elif black_id == self.bot_id.lower():
                opponent = white
                opponent_color = chess.WHITE
            else:
                return

            opponent_id = str(
                opponent.get("id") or opponent.get("name") or ""
            ).strip().lower()

            if not opponent_id:
                return

            moves_text = str(state.get("moves") or "").strip()
            moves = moves_text.split() if moves_text else []

            recorder = OpponentGameRecorder()
            count = recorder.record_opponent_moves(
                game_id=game_id,
                opponent_id=opponent_id,
                initial_fen=full.get("initialFen") or "startpos",
                moves_uci=moves,
                opponent_color=opponent_color,
            )

            if count:
                self.log(
                    f"Predictor learned {count} new move(s) from {opponent_id}.",
                    "success",
                )

        except Exception as exc:
            # Learning failures must never interrupt the online chess game.
            self.log(
                f"Opponent learning skipped: {type(exc).__name__}: {exc}",
                "muted",
            )

    def _process_game_state(
        self,
        game_id: str,
        full: dict[str, Any],
        state: dict[str, Any],
        bot_color: chess.Color,
        _last_acted_moves: tuple[str, ...] | None,
    ) -> None:
        if state.get("status") not in (None, "started"):
            self.log(f"Game finished: status={state.get('status')} winner={state.get('winner')}", "success")
            return

        board = self._board_from_game(full, state)
        # Do not stop merely because a draw is claimable: the engine can still
        # choose a legal move if no draw-claim action is sent through the API.
        if board.is_game_over():
            return
        if board.turn != bot_color:
            return

        self._track_opponent_move(game_id, board, state, bot_color)
        self.log(f"Online position received ({board.fullmove_number}. move). CHESS-AI is thinking…", "engine")
        opponent_color = not bot_color
        opponent_player = (
            full.get("white") or {}
            if opponent_color == chess.WHITE
            else full.get("black") or {}
        )
        opponent_id = str(
            opponent_player.get("id") or opponent_player.get("name") or ""
        ).strip().lower()

        session_key = (game_id, opponent_id)
        if self._search_engine is None or self._search_session != session_key:
            self._search_engine = SearchEngine(
                time_limit=self.time_limit,
                opponent_id=opponent_id or None,
                game_id=game_id,
            )
            self._search_session = session_key
        else:
            self._search_engine.opponent_id = opponent_id or None
            self._search_engine.game_id = game_id

        # With a clock, budget from remaining time; time_limit is the fallback
        # for games without clock data (e.g. correspondence).
        move_time = self.time_limit
        clock = clock_seconds(state, bot_color == chess.WHITE)
        if clock is not None:
            # time_limit is the hard per-move ceiling, so the prompt value is honoured.
            move_time = allocate_time(*clock, max_time=self.time_limit)
        self._search_engine.time_limit = move_time

        move = None
        if self.external_engine is not None:
            started = time.monotonic()
            candidate = self.external_engine.best_move(board, move_time)
            elapsed = time.monotonic() - started
            if candidate is not None and candidate in board.legal_moves:
                move = candidate
                # External engines do not report node counts here, so record the
                # real wall-clock time instead of zeros.
                result = SearchResult(move, 0, 0, 0, elapsed, elapsed > move_time)
        if move is None:
            result = self._search_engine.search(board, max_depth=self.depth)
            move = result.move
        if move is None or move not in board.legal_moves:
            raise LichessAPIError("CHESS-AI did not produce a legal move; no move was sent.")

        # The material guard is only for the built-in engine. Stockfish plays
        # deliberate sacrifices, which a one-ply guard would wrongly undo.
        safe = move if self.external_engine is not None else pick_safe_move(
            board, move, engine=self._search_engine
        )
        if safe != move:
            self.log(f"Material guard replaced {board.san(move)} with {board.san(safe)}.", "muted")
            move = safe
            result = SearchResult(move, 0, 0, 0, 0.0, False)

        san = board.san(move)
        self.client.submit_move(game_id, move.uci())
        nps = int(result.nodes / max(result.elapsed, 1e-9))
        self.log(
            f"Sent to Lichess: {san} ({move.uci()}) | depth={result.depth} "
            f"nodes={result.nodes} nps={nps} time={result.elapsed:.2f}s "
            f"tt={result.tt_hits} lmr={result.lmr_reductions} "
            f"nmp={result.null_move_prunes}",
            "success",
        )
        if result.timed_out:
            self.log("Search reached its time limit; sent the best completed iteration.")

    def run(self) -> None:
        """Authenticate, then process the official account event stream."""
        try:
            account = self.client.get_account()
            self.bot_id = str(account.get("id") or "").lower()
            self.bot_username = str(account.get("username") or account.get("name") or "")
            if not self.bot_id:
                raise LichessAPIError("Could not determine the authenticated Lichess account ID.")
            if str(account.get("title") or "").upper() != "BOT":
                raise LichessAPIError(
                    "This is not a Lichess BOT account. Use a separate, dedicated BOT account; do not use your personal account."
                )
            self.log(f"Connected as BOT {self.bot_username}.", "success")
            if self.public_challenges:
                self.log(
                    "PUBLIC MODE: accepting casual standard challenges "
                    "from any Lichess user.",
                    "success",
                )
            else:
                self.log(
                    "Waiting for casual standard challenges from: "
                    + ", ".join(sorted(self.allowed_challengers)),
                    "muted",
                )

            while not self.stop_event.is_set():
                if (
                    self._pending_game_start
                    and time.monotonic() - self._pending_since > 45.0
                ):
                    self._pending_game_start = False
                    self.log("No gameStart event arrived after the accepted challenge; ready for another challenge.", "muted")
                try:
                    received_any = False
                    pending_challenge: dict[str, Any] | None = None
                    pending_game: dict[str, Any] | None = None
                    event_stream = self.client.stream("/api/stream/event", self.stop_event)
                    try:
                        for event in event_stream:
                            received_any = True
                            if self.stop_event.is_set():
                                break
                            event_type = event.get("type")
                            if event_type == "challenge":
                                challenge = event.get("challenge") or {}
                                if challenge.get("status") in (None, "created"):
                                    pending_challenge = challenge
                                    break
                            elif event_type == "gameStart":
                                pending_game = event.get("game") or {}
                                break
                    finally:
                        # Close the long-running event stream before issuing an
                        # accept/move request or opening the game stream.
                        close_stream = getattr(event_stream, "close", None)
                        if callable(close_stream):
                            close_stream()

                    if self.stop_event.is_set():
                        break
                    if pending_challenge is not None:
                        self._handle_challenge(pending_challenge)
                    elif pending_game is not None:
                        self._handle_game_start(pending_game)
                    elif not received_any:
                        self.stop_event.wait(1.0)
                except LichessAPIError as exc:
                    if exc.status == 429:
                        self.log("Rate limit: waiting 60 seconds before reconnecting.", "error")
                        self.stop_event.wait(60.0)
                    else:
                        self.log(str(exc), "error")
                        self.stop_event.wait(3.0)
                except (TimeoutError, socket.timeout):
                    self.stop_event.wait(1.0)

        finally:
            self.client.clear_token()
            self.log("Lichess Bot disconnected; token cleared from memory.", "muted")
