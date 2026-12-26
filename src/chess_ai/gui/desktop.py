"""CHESS-AI desktop GUI: graphical board + built-in terminal.

Dependencies:
- Python standard library (tkinter)
- python-chess
- Existing project module: chess_ai.engine.search.search_best_move

Run from the project root with PYTHONPATH=src.
"""

from __future__ import annotations

import atexit
import queue
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText
from typing import Any

import chess

from chess_ai.engine.external import ExternalEngine, find_uci_binary
from chess_ai.engine.search import SearchEngine, SearchResult
from chess_ai.platform.lichess_bot import LichessBotService
from chess_ai.platform.manual_bridge import (
    PositionBridgeError,
    board_from_fen,
    move_details,
    parse_move,
)


# Neutral, high-contrast board palette. Unicode chess symbols are rendered by
# the system font fallback; users can still play through click-to-move.
LIGHT_SQUARE = "#E8DCC8"
DARK_SQUARE = "#78917B"
SELECTED_SQUARE = "#D7B85A"
LEGAL_DOT = "#2F6E55"
APP_BG = "#171B20"
PANEL_BG = "#20262D"
TEXT = "#E7EDF3"
MUTED = "#AAB6C2"
ACCENT = "#72B7A1"
ERROR = "#F08A85"

# Use filled (black-codepoint) chess glyphs for BOTH sides, then color and
# outline them in the canvas. This avoids the thin, hollow white-piece glyphs
# produced by many Linux fonts.
PIECE_SYMBOLS = {
    chess.Piece(chess.KING, chess.WHITE): "♚",
    chess.Piece(chess.QUEEN, chess.WHITE): "♛",
    chess.Piece(chess.ROOK, chess.WHITE): "♜",
    chess.Piece(chess.BISHOP, chess.WHITE): "♝",
    chess.Piece(chess.KNIGHT, chess.WHITE): "♞",
    chess.Piece(chess.PAWN, chess.WHITE): "♟",
    chess.Piece(chess.KING, chess.BLACK): "♚",
    chess.Piece(chess.QUEEN, chess.BLACK): "♛",
    chess.Piece(chess.ROOK, chess.BLACK): "♜",
    chess.Piece(chess.BISHOP, chess.BLACK): "♝",
    chess.Piece(chess.KNIGHT, chess.BLACK): "♞",
    chess.Piece(chess.PAWN, chess.BLACK): "♟",
}


OPPONENT_CHESS_AI = "CHESS-AI"
OPPONENT_STOCKFISH = "Stockfish"
OPPONENT_HOT_SEAT = "Hot seat (me vs me)"


class ChessAIDesktop:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("CHESS-AI | Desktop")
        self.root.geometry("1180x800")
        self.root.minsize(940, 680)
        self.root.configure(bg=APP_BG)

        self.board = chess.Board()
        # Reuse the search engine between local moves so its bounded TT and
        # history heuristic can benefit from previous positions.
        self.local_engine = SearchEngine(time_limit=None)
        self.human_color = chess.WHITE
        self.engine_color = chess.BLACK
        self.selected_square: chess.Square | None = None
        self.legal_targets: set[chess.Square] = set()
        self.last_move: chess.Move | None = None
        self.best_move_uci: str | None = None
        self.search_running = False
        self.search_generation = 0
        self.result_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.move_history: list[str] = []
        self.lichess_service: LichessBotService | None = None
        self.lichess_thread: threading.Thread | None = None
        self.lichess_window: tk.Toplevel | None = None
        self.lichess_status_var = tk.StringVar(value="Disconnected")

        self.depth_var = tk.StringVar(value="6")
        self.time_var = tk.StringVar(value="1.5")
        self.side_var = tk.StringVar(value="White")
        self.opponent_var = tk.StringVar(value=OPPONENT_CHESS_AI)
        self.stockfish: ExternalEngine | None = None
        self.status_var = tk.StringVar(value="Ready · White to move")
        self.fen_var = tk.StringVar(value=self.board.fen())
        self.command_var = tk.StringVar()
        self.site_move_var = tk.StringVar(value="No move copied yet")

        self._build_style()
        self._build_ui()
        self._draw_board()
        self._sync_fen()
        self._log("CHESS-AI desktop ready.", "success")
        self._log("Play by clicking a piece, then its destination square.")
        self._log("Type 'help' in the terminal for commands.", "muted")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll_worker_queue)

    # ---------------------------- UI construction -------------------------
    def _build_style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "TCombobox",
            fieldbackground="#303841",
            background="#303841",
            foreground=TEXT,
            arrowcolor=TEXT,
        )
        style.configure(
            "TButton",
            padding=(10, 7),
            background="#303A44",
            foreground=TEXT,
            borderwidth=0,
        )
        style.map("TButton", background=[("active", "#40505D")])

    def _build_ui(self) -> None:
        header = tk.Frame(self.root, bg=APP_BG)
        header.pack(fill="x", padx=16, pady=(12, 8))

        title_box = tk.Frame(header, bg=APP_BG)
        title_box.pack(side="left")
        tk.Label(
            title_box,
            text="CHESS-AI",
            bg=APP_BG,
            fg=TEXT,
            font=("DejaVu Sans", 20, "bold"),
        ).pack(anchor="w")
        tk.Label(
            title_box,
            text="LOCAL ENGINE  ·  DESKTOP + LICHESS BOT",
            bg=APP_BG,
            fg=MUTED,
            font=("DejaVu Sans", 8, "bold"),
        ).pack(anchor="w")

        self.status_label = tk.Label(
            header,
            textvariable=self.status_var,
            bg=APP_BG,
            fg=ACCENT,
            font=("DejaVu Sans", 10),
        )
        self.status_label.pack(side="right", padx=8)

        toolbar = tk.Frame(self.root, bg=PANEL_BG, padx=10, pady=9)
        toolbar.pack(fill="x", padx=16, pady=(0, 10))

        self._button(toolbar, "New Game", self.new_game).pack(side="left", padx=3)
        self._button(toolbar, "Undo", self.undo_move).pack(side="left", padx=3)
        self._button(toolbar, "Engine Move", self.analyze_and_play).pack(side="left", padx=3)
        self._button(toolbar, "Lichess Bot", self.open_lichess_window).pack(side="left", padx=3)

        tk.Label(toolbar, text="You play:", bg=PANEL_BG, fg=MUTED).pack(
            side="left", padx=(16, 4)
        )
        side_box = ttk.Combobox(
            toolbar,
            textvariable=self.side_var,
            values=("White", "Black"),
            state="readonly",
            width=8,
        )
        side_box.pack(side="left", padx=3)
        side_box.bind("<<ComboboxSelected>>", self._side_changed)

        tk.Label(toolbar, text="Opponent:", bg=PANEL_BG, fg=MUTED).pack(
            side="left", padx=(14, 4)
        )
        opponent_box = ttk.Combobox(
            toolbar,
            textvariable=self.opponent_var,
            values=(OPPONENT_CHESS_AI, OPPONENT_STOCKFISH, OPPONENT_HOT_SEAT),
            state="readonly",
            width=18,
        )
        opponent_box.pack(side="left", padx=3)
        opponent_box.bind("<<ComboboxSelected>>", self._opponent_changed)

        tk.Label(toolbar, text="Depth", bg=PANEL_BG, fg=MUTED).pack(
            side="left", padx=(14, 4)
        )
        tk.Entry(
            toolbar,
            textvariable=self.depth_var,
            width=4,
            bg="#303841",
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
        ).pack(side="left", padx=3, ipady=5)

        tk.Label(toolbar, text="Time (s)", bg=PANEL_BG, fg=MUTED).pack(
            side="left", padx=(10, 4)
        )
        tk.Entry(
            toolbar,
            textvariable=self.time_var,
            width=5,
            bg="#303841",
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
        ).pack(side="left", padx=3, ipady=5)

        main = tk.Frame(self.root, bg=APP_BG)
        main.pack(fill="both", expand=True, padx=16, pady=(0, 10))
        main.columnconfigure(0, weight=5, minsize=480)
        main.columnconfigure(1, weight=4, minsize=360)
        main.rowconfigure(0, weight=1)

        board_panel = tk.Frame(main, bg=PANEL_BG, padx=12, pady=12)
        board_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        board_panel.rowconfigure(0, weight=1)
        board_panel.columnconfigure(0, weight=1)

        self.canvas = tk.Canvas(
            board_panel,
            width=600,
            height=600,
            bg=PANEL_BG,
            highlightthickness=0,
            cursor="hand2",
        )
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind("<Button-1>", self._on_board_click)
        self.canvas.bind("<Configure>", lambda _event: self._draw_board())

        board_footer = tk.Frame(board_panel, bg=PANEL_BG)
        board_footer.grid(row=1, column=0, sticky="ew", pady=(9, 0))
        tk.Label(
            board_footer,
            text="Click a piece → click a highlighted destination",
            bg=PANEL_BG,
            fg=MUTED,
            font=("DejaVu Sans", 9),
        ).pack(side="left")
        self._button(board_footer, "Copy FEN", self.copy_fen).pack(side="right")

        terminal_panel = tk.Frame(main, bg=PANEL_BG, padx=10, pady=10)
        terminal_panel.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        terminal_panel.rowconfigure(1, weight=1)
        terminal_panel.columnconfigure(0, weight=1)

        terminal_heading = tk.Frame(terminal_panel, bg=PANEL_BG)
        terminal_heading.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        tk.Label(
            terminal_heading,
            text="ENGINE TERMINAL",
            bg=PANEL_BG,
            fg=TEXT,
            font=("DejaVu Sans", 10, "bold"),
        ).pack(side="left")
        tk.Label(
            terminal_heading,
            text="LOCAL",
            bg=PANEL_BG,
            fg=ACCENT,
            font=("DejaVu Sans", 8, "bold"),
        ).pack(side="right")

        self.console = ScrolledText(
            terminal_panel,
            height=20,
            wrap="word",
            bg="#11161B",
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            font=("DejaVu Sans Mono", 9),
            padx=9,
            pady=8,
            state="disabled",
        )
        self.console.grid(row=1, column=0, sticky="nsew")
        self.console.tag_config("success", foreground="#88D5AE")
        self.console.tag_config("error", foreground=ERROR)
        self.console.tag_config("muted", foreground=MUTED)
        self.console.tag_config("engine", foreground="#91C9EE")

        command_row = tk.Frame(terminal_panel, bg=PANEL_BG)
        command_row.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        command_row.columnconfigure(1, weight=1)
        tk.Label(command_row, text=">", bg=PANEL_BG, fg=ACCENT).grid(
            row=0, column=0, sticky="w", padx=(2, 7)
        )
        self.command_entry = tk.Entry(
            command_row,
            textvariable=self.command_var,
            bg="#303841",
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            font=("DejaVu Sans Mono", 9),
        )
        self.command_entry.grid(row=0, column=1, sticky="ew", ipady=7, padx=(0, 5))
        self.command_entry.bind("<Return>", self._run_command)
        self._button(command_row, "Run", self._run_command).grid(row=0, column=2)

        bridge = tk.Frame(self.root, bg=PANEL_BG, padx=12, pady=10)
        bridge.pack(fill="x", padx=16, pady=(0, 14))
        bridge.columnconfigure(1, weight=1)
        tk.Label(
            bridge,
            text="MANUAL SITE BRIDGE",
            bg=PANEL_BG,
            fg=TEXT,
            font=("DejaVu Sans", 9, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=(0, 12))
        tk.Label(
            bridge,
            text="Paste an allowed analysis position FEN:",
            bg=PANEL_BG,
            fg=MUTED,
            font=("DejaVu Sans", 8),
        ).grid(row=0, column=1, sticky="w")

        self.fen_entry = tk.Entry(
            bridge,
            textvariable=self.fen_var,
            bg="#303841",
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            font=("DejaVu Sans Mono", 8),
        )
        self.fen_entry.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(7, 8), ipady=7)

        action_row = tk.Frame(bridge, bg=PANEL_BG)
        action_row.grid(row=2, column=0, columnspan=2, sticky="ew")
        self._button(action_row, "Load FEN", self.load_fen).pack(side="left", padx=(0, 5))
        self._button(action_row, "Copy Best Move", self.copy_best_move).pack(side="left", padx=5)
        tk.Label(
            action_row,
            textvariable=self.site_move_var,
            bg=PANEL_BG,
            fg=ACCENT,
            font=("DejaVu Sans Mono", 9),
        ).pack(side="left", padx=12)

        note = tk.Label(
            bridge,
            text=(
                "Manual transfer only: use on analysis boards, puzzles, or games where external engine help is allowed. "
                "No browser automation or live-game assistance."
            ),
            bg=PANEL_BG,
            fg=MUTED,
            font=("DejaVu Sans", 8),
            justify="left",
            wraplength=900,
        )
        note.grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))

    @staticmethod
    def _button(parent: tk.Widget, label: str, command: Any) -> ttk.Button:
        return ttk.Button(parent, text=label, command=command)

    # -------------------------- Lichess Bot window ------------------------
    def open_lichess_window(self) -> None:
        if self.lichess_window is not None and self.lichess_window.winfo_exists():
            self.lichess_window.deiconify()
            self.lichess_window.lift()
            return

        window = tk.Toplevel(self.root)
        self.lichess_window = window
        window.title("CHESS-AI · Lichess Bot")
        window.geometry("620x430")
        window.resizable(False, False)
        window.configure(bg=APP_BG)
        window.protocol("WM_DELETE_WINDOW", window.withdraw)

        body = tk.Frame(window, bg=PANEL_BG, padx=18, pady=16)
        body.pack(fill="both", expand=True, padx=14, pady=14)
        tk.Label(
            body, text="LICHESS BOT CONNECTION", bg=PANEL_BG, fg=TEXT,
            font=("DejaVu Sans", 13, "bold"),
        ).pack(anchor="w")
        tk.Label(
            body,
            text=(
                "Connect a dedicated Lichess BOT account. This does not work with your normal account. "
                "The token is held in memory only and cleared after disconnect."
            ),
            bg=PANEL_BG, fg=MUTED, justify="left", wraplength=560,
            font=("DejaVu Sans", 9),
        ).pack(anchor="w", pady=(5, 12))

        tk.Label(body, text="Allowed challenger usernames (comma-separated)", bg=PANEL_BG, fg=TEXT).pack(anchor="w")
        self.lichess_allowed_entry = tk.Entry(
            body, bg="#303841", fg=TEXT, insertbackground=TEXT, relief="flat",
            font=("DejaVu Sans Mono", 10),
        )
        self.lichess_allowed_entry.pack(fill="x", pady=(4, 11), ipady=7)

        tk.Label(body, text="BOT account API token (scope: bot:play)", bg=PANEL_BG, fg=TEXT).pack(anchor="w")
        self.lichess_token_entry = tk.Entry(
            body, show="●", bg="#303841", fg=TEXT, insertbackground=TEXT,
            relief="flat", font=("DejaVu Sans Mono", 10),
        )
        self.lichess_token_entry.pack(fill="x", pady=(4, 8), ipady=7)

        links = tk.Frame(body, bg=PANEL_BG)
        links.pack(fill="x", pady=(0, 10))
        self._button(
            links, "Open Lichess token page",
            lambda: webbrowser.open("https://lichess.org/account/oauth/token"),
        ).pack(side="left")
        tk.Label(
            links, text="Create the token on the BOT account, not your personal account.",
            bg=PANEL_BG, fg=MUTED, font=("DejaVu Sans", 8),
        ).pack(side="left", padx=8)

        controls = tk.Frame(body, bg=PANEL_BG)
        controls.pack(fill="x", pady=(5, 8))
        self._button(controls, "Connect and run bot", self.connect_lichess).pack(side="left", padx=(0, 7))
        self._button(controls, "Disconnect", self.stop_lichess).pack(side="left")

        status_line = tk.Frame(body, bg=PANEL_BG)
        status_line.pack(fill="x", pady=(8, 0))
        tk.Label(status_line, text="Status:", bg=PANEL_BG, fg=MUTED).pack(side="left")
        tk.Label(
            status_line, textvariable=self.lichess_status_var, bg=PANEL_BG,
            fg=ACCENT, font=("DejaVu Sans", 9, "bold"),
        ).pack(side="left", padx=7)

        tk.Label(
            body,
            text=(
                "Safety: the bot only accepts casual standard challenges from the usernames above. "
                "It will not accept rated games or challenges from other accounts."
            ),
            bg=PANEL_BG, fg="#E7C98A", justify="left", wraplength=560,
            font=("DejaVu Sans", 8),
        ).pack(anchor="w", pady=(12, 0))

    def connect_lichess(self) -> None:
        if self.lichess_thread is not None and self.lichess_thread.is_alive():
            self._log("Lichess Bot is already running.", "muted")
            return
        token = self.lichess_token_entry.get().strip()
        names = {
            value.strip().lower()
            for value in self.lichess_allowed_entry.get().split(",")
            if value.strip()
        }
        if not token:
            messagebox.showerror("Lichess token missing", "Paste the BOT account token with bot:play permission.")
            return
        if not names:
            messagebox.showerror(
                "Challenger list missing",
                "Enter the username of the normal Lichess account that will challenge your bot.",
            )
            return
        try:
            depth, seconds = self._read_search_settings()
            service = LichessBotService(
                token,
                names,
                depth=depth,
                time_limit=seconds,
                on_log=lambda message, tag="muted": self.result_queue.put(("log", (message, tag))),
            )
        except (ValueError, TypeError) as exc:
            messagebox.showerror("Invalid Lichess settings", str(exc))
            return

        # Remove the visible copy immediately; the service keeps it only in memory.
        self.lichess_token_entry.delete(0, "end")
        self.lichess_service = service
        self.lichess_status_var.set("Connecting…")
        self._log("Starting official Lichess Bot API connection…", "success")

        def worker() -> None:
            try:
                service.run()
            except Exception as exc:
                self.result_queue.put(("log", (f"Lichess connection failed: {exc}", "error")))
            finally:
                self.result_queue.put(("lichess_status", "Disconnected"))

        self.lichess_thread = threading.Thread(
            target=worker, name="lichess-bot-api", daemon=True
        )
        self.lichess_thread.start()

    def stop_lichess(self) -> None:
        if (
            self.lichess_service is None
            or self.lichess_thread is None
            or not self.lichess_thread.is_alive()
        ):
            self.lichess_status_var.set("Disconnected")
            return
        self.lichess_status_var.set("Stopping…")
        self.lichess_service.stop()
        self._log("Disconnect requested; waiting for the API stream to close…", "muted")

    def _on_close(self) -> None:
        if self.lichess_service is not None:
            self.lichess_service.stop()
        self.root.destroy()

    # ------------------------------- Logging ------------------------------
    def _log(self, message: str, tag: str | None = None) -> None:
        self.console.configure(state="normal")
        prefix = ""
        self.console.insert("end", prefix + message + "\n", tag or "normal")
        self.console.see("end")
        self.console.configure(state="disabled")

    def _set_status(self, text: str, color: str = ACCENT) -> None:
        self.status_var.set(text)
        self.status_label.configure(fg=color)

    # ------------------------------ Board UI ------------------------------
    def _display_to_square(self, row: int, col: int) -> chess.Square:
        if self.human_color == chess.WHITE:
            file_index = col
            rank_index = 7 - row
        else:
            file_index = 7 - col
            rank_index = row
        return chess.square(file_index, rank_index)

    def _square_to_display(self, square: chess.Square) -> tuple[int, int]:
        file_index = chess.square_file(square)
        rank_index = chess.square_rank(square)
        if self.human_color == chess.WHITE:
            return 7 - rank_index, file_index
        return rank_index, 7 - file_index

    def _draw_board(self) -> None:
        self.canvas.delete("all")
        width = max(self.canvas.winfo_width(), 480)
        height = max(self.canvas.winfo_height(), 480)
        board_size = min(width, height) - 22
        square_size = board_size / 8
        x0 = (width - board_size) / 2
        y0 = (height - board_size) / 2

        for row in range(8):
            for col in range(8):
                square = self._display_to_square(row, col)
                x1 = x0 + col * square_size
                y1 = y0 + row * square_size
                x2 = x1 + square_size
                y2 = y1 + square_size
                base = LIGHT_SQUARE if (row + col) % 2 == 0 else DARK_SQUARE
                fill = base
                if self.last_move and square in (self.last_move.from_square, self.last_move.to_square):
                    fill = "#B5A56A"
                if square == self.selected_square:
                    fill = SELECTED_SQUARE
                self.canvas.create_rectangle(
                    x1, y1, x2, y2, fill=fill, outline=fill
                )

                piece = self.board.piece_at(square)
                if piece:
                    symbol = PIECE_SYMBOLS[piece]
                    cx = (x1 + x2) / 2
                    cy = (y1 + y2) / 2
                    font = ("DejaVu Sans", max(24, int(square_size * 0.70)), "bold")
                    # Draw a contrasting eight-direction outline, then the solid glyph.
                    # White pieces are ivory-filled with a dark edge; black pieces are
                    # charcoal-filled with a light edge.
                    foreground = "#FFFDF5" if piece.color == chess.WHITE else "#182028"
                    outline = "#182028" if piece.color == chess.WHITE else "#F4EBDD"
                    offset = max(1, int(square_size * 0.014))
                    for dx, dy in (
                        (-offset, 0), (offset, 0), (0, -offset), (0, offset),
                        (-offset, -offset), (-offset, offset),
                        (offset, -offset), (offset, offset),
                    ):
                        self.canvas.create_text(
                            cx + dx, cy + dy, text=symbol, font=font, fill=outline
                        )
                    self.canvas.create_text(
                        cx, cy, text=symbol, font=font, fill=foreground
                    )

                if square in self.legal_targets:
                    radius = square_size * (0.13 if self.board.piece_at(square) else 0.09)
                    cx = (x1 + x2) / 2
                    cy = (y1 + y2) / 2
                    self.canvas.create_oval(
                        cx - radius,
                        cy - radius,
                        cx + radius,
                        cy + radius,
                        fill=LEGAL_DOT,
                        outline="",
                    )

                # Coordinate labels on the outer squares.
                if col == 0:
                    rank_label = str(chess.square_rank(square) + 1)
                    self.canvas.create_text(
                        x1 + 7,
                        y1 + 7,
                        text=rank_label,
                        anchor="nw",
                        fill="#52655A",
                        font=("DejaVu Sans", 8, "bold"),
                    )
                if row == 7:
                    file_label = chess.FILE_NAMES[chess.square_file(square)]
                    self.canvas.create_text(
                        x2 - 7,
                        y2 - 6,
                        text=file_label,
                        anchor="se",
                        fill="#52655A",
                        font=("DejaVu Sans", 8, "bold"),
                    )

        if self.board.is_check():
            king_square = self.board.king(self.board.turn)
            if king_square is not None:
                row, col = self._square_to_display(king_square)
                x1 = x0 + col * square_size
                y1 = y0 + row * square_size
                self.canvas.create_rectangle(
                    x1 + 2, y1 + 2, x1 + square_size - 2, y1 + square_size - 2,
                    outline="#D94D4D", width=4
                )

    def _on_board_click(self, event: tk.Event) -> None:
        width = max(self.canvas.winfo_width(), 480)
        height = max(self.canvas.winfo_height(), 480)
        board_size = min(width, height) - 22
        square_size = board_size / 8
        x0 = (width - board_size) / 2
        y0 = (height - board_size) / 2
        col = int((event.x - x0) // square_size)
        row = int((event.y - y0) // square_size)
        if not (0 <= row < 8 and 0 <= col < 8):
            return
        square = self._display_to_square(row, col)

        if self.search_running:
            self._log("Engine is searching; wait for the current move.", "muted")
            return
        if self.board.is_game_over(claim_draw=True):
            return
        if self.board.turn != self._human_side():
            self._log("It is the engine's turn.", "muted")
            return

        piece = self.board.piece_at(square)
        if self.selected_square is None:
            if piece and piece.color == self._human_side():
                self._select_square(square)
            return

        if square == self.selected_square:
            self.selected_square = None
            self.legal_targets.clear()
            self._draw_board()
            return

        candidate_moves = [
            move for move in self.board.legal_moves
            if move.from_square == self.selected_square and move.to_square == square
        ]
        if candidate_moves:
            # Default to queen promotion; the terminal command supports explicit UCI promotion suffixes.
            move = next((m for m in candidate_moves if m.promotion == chess.QUEEN), candidate_moves[0])
            self._play_human_move(move)
            return

        if piece and piece.color == self._human_side():
            self._select_square(square)
        else:
            self._log("That is not a legal destination.", "error")

    def _select_square(self, square: chess.Square) -> None:
        self.selected_square = square
        self.legal_targets = {
            move.to_square for move in self.board.legal_moves
            if move.from_square == square
        }
        self._draw_board()

    # ---------------------------- Game controls ---------------------------
    def _human_side(self) -> chess.Color:
        """Side the user may move: the side to move in hot-seat mode."""
        if self.opponent_var.get() == OPPONENT_HOT_SEAT:
            return self.board.turn
        return self.human_color

    def _opponent_changed(self, _event: tk.Event | None = None) -> None:
        choice = self.opponent_var.get()
        self._log(f"Opponent set to: {choice}.", "success")
        self.new_game()

    def _ensure_stockfish(self) -> ExternalEngine:
        if self.stockfish is None:
            binary = find_uci_binary()
            if binary is None:
                raise RuntimeError(
                    "Stockfish was not found. Install it or set STOCKFISH_PATH."
                )
            self.stockfish = ExternalEngine(binary, hash_mb=128, skill_level=20)
            atexit.register(self.stockfish.close)
        return self.stockfish

    def _side_changed(self, _event: tk.Event | None = None) -> None:
        if self.search_running:
            self.side_var.set("White" if self.human_color == chess.WHITE else "Black")
            self._log("Wait for the current engine search before changing sides.", "muted")
            return
        self.human_color = chess.WHITE if self.side_var.get() == "White" else chess.BLACK
        self.engine_color = not self.human_color
        self._log(f"You will play {self.side_var.get()}.", "success")
        self.new_game()

    def new_game(self) -> None:
        if self.search_running:
            self._log("Wait for the current engine search to finish before starting a new game.", "muted")
            return
        self.search_generation += 1
        self.board = chess.Board()
        self.last_move = None
        self.selected_square = None
        self.legal_targets.clear()
        self.best_move_uci = None
        self.move_history.clear()
        self._sync_fen()
        self._draw_board()
        self._set_status("New game · White to move")
        self._log("--- New game ---", "success")
        if self.board.turn == self.engine_color:
            self._start_engine_search()

    def undo_move(self) -> None:
        if self.search_running:
            self._log("Wait for the engine search to finish before undoing.", "muted")
            return
        if not self.board.move_stack:
            self._log("No move to undo.", "muted")
            return
        move = self.board.pop()
        self.last_move = self.board.peek() if self.board.move_stack else None
        self.selected_square = None
        self.legal_targets.clear()
        self._sync_fen()
        self._draw_board()
        self._set_status(self._turn_status())
        self._log(f"Undo: {move.uci()}", "muted")

    def _play_human_move(self, move: chess.Move) -> None:
        san = self.board.san(move)
        details = move_details(self.board, move)
        self.board.push(move)
        self.last_move = move
        self.move_history.append(details["uci"])
        self.selected_square = None
        self.legal_targets.clear()
        self._sync_fen()
        self._draw_board()
        self._log(f"You: {san} ({details['uci']})")
        self._after_move()

    def _play_engine_move(self, move: chess.Move, result: Any, auto_engine: bool = True) -> None:
        if move not in self.board.legal_moves:
            self._log("Engine result became illegal; ignoring it.", "error")
            return
        san = self.board.san(move)
        self.board.push(move)
        self.last_move = move
        self.best_move_uci = move.uci()
        self.move_history.append(move.uci())
        self.selected_square = None
        self.legal_targets.clear()
        self._sync_fen()
        self._draw_board()
        self.site_move_var.set(f"Best move: {san} / {move.uci()}")
        nps = int(result.nodes / max(result.elapsed, 1e-9))
        self._log(
            f"CHESS-AI: {san} ({move.uci()}) | depth={result.depth} "
            f"nodes={result.nodes} nps={nps} time={result.elapsed:.2f}s "
            f"score={result.score} tt={result.tt_hits} "
            f"lmr={result.lmr_reductions} nmp={result.null_move_prunes}",
            "engine",
        )
        if result.timed_out:
            self._log("Search reached its time limit; using the best completed iteration.", "muted")
        self._after_move(auto_engine=auto_engine)

    def _after_move(self, auto_engine: bool = True) -> None:
        self._set_status(self._turn_status())
        if self.board.is_game_over(claim_draw=True):
            outcome = self.board.outcome(claim_draw=True)
            if outcome is not None:
                self._log(
                    f"GAME OVER: {outcome.result()} ({outcome.termination.name})",
                    "success",
                )
            return
        if (
            auto_engine
            and self.opponent_var.get() != OPPONENT_HOT_SEAT
            and self.board.turn == self.engine_color
        ):
            self._start_engine_search()

    def _turn_status(self) -> str:
        side = "White" if self.board.turn == chess.WHITE else "Black"
        suffix = " · Check" if self.board.is_check() else ""
        return f"{side} to move{suffix}"

    # ----------------------------- Engine worker --------------------------
    def _read_search_settings(self) -> tuple[int, float]:
        try:
            depth = int(self.depth_var.get().strip())
        except ValueError as exc:
            raise ValueError("Depth must be an integer.") from exc
        try:
            seconds = float(self.time_var.get().strip())
        except ValueError as exc:
            raise ValueError("Time must be a number of seconds.") from exc
        if not 1 <= depth <= 30:
            raise ValueError("Depth must be between 1 and 30.")
        if not 0.05 <= seconds <= 60:
            raise ValueError("Time must be between 0.05 and 60 seconds.")
        return depth, seconds

    def analyze_and_play(self) -> None:
        self._start_engine_search(force=True)

    def _start_engine_search(self, force: bool = False) -> None:
        if self.search_running:
            self._log("A search is already running.", "muted")
            return
        if self.board.is_game_over(claim_draw=True):
            self._log("The current position is already over.", "muted")
            return
        if not force and self.board.turn != self.engine_color:
            return
        try:
            depth, seconds = self._read_search_settings()
        except ValueError as exc:
            self._log(str(exc), "error")
            messagebox.showerror("Invalid engine settings", str(exc))
            return

        use_stockfish = self.opponent_var.get() == OPPONENT_STOCKFISH
        external = None
        if use_stockfish:
            try:
                external = self._ensure_stockfish()
            except Exception as exc:
                self._log(str(exc), "error")
                messagebox.showerror("Stockfish", str(exc))
                return

        snapshot = self.board.copy(stack=True)
        self.search_generation += 1
        generation = self.search_generation
        self.search_running = True
        self._set_status("CHESS-AI is thinking…", "#91C9EE")
        self._log(
            f"Search started: depth={depth}, time={seconds:.2f}s, "
            f"side={'White' if snapshot.turn else 'Black'}",
            "engine",
        )

        def worker() -> None:
            try:
                if external is not None:
                    move = external.best_move(snapshot, seconds)
                    result = SearchResult(move, 0, 0, 0, 0.0, False)
                else:
                    self.local_engine.time_limit = seconds
                    result = self.local_engine.search(snapshot, max_depth=depth)
                self.result_queue.put(("result", (generation, snapshot.fen(), result, not force)))
            except Exception as exc:  # propagate worker errors safely to UI thread
                self.result_queue.put(("error", (generation, str(exc))))

        threading.Thread(target=worker, name="chess-ai-search", daemon=True).start()

    def _poll_worker_queue(self) -> None:
        try:
            while True:
                kind, payload = self.result_queue.get_nowait()
                if kind == "result":
                    generation, searched_fen, result, auto_engine = payload
                    if generation != self.search_generation:
                        continue
                    self.search_running = False
                    if self.board.fen() != searched_fen:
                        self._log("Position changed during search; stale result discarded.", "muted")
                        self._set_status(self._turn_status())
                        continue
                    if result.move is None:
                        self._log("Engine returned no move for this position.", "muted")
                        self._set_status(self._turn_status())
                        continue
                    self._play_engine_move(result.move, result, auto_engine=auto_engine)
                elif kind == "error":
                    generation, error_text = payload
                    if generation == self.search_generation:
                        self.search_running = False
                        self._set_status("Engine error", ERROR)
                        self._log(f"Engine error: {error_text}", "error")
                elif kind == "log":
                    message, tag = payload
                    self._log(message, tag)
                elif kind == "lichess_status":
                    self.lichess_status_var.set(str(payload))
        except queue.Empty:
            pass
        self.root.after(100, self._poll_worker_queue)

    # -------------------------- FEN / site bridge -------------------------
    def _sync_fen(self) -> None:
        self.fen_var.set(self.board.fen())

    def load_fen(self) -> None:
        if self.search_running:
            self._log("Wait for the current engine search to finish before loading a FEN.", "muted")
            return
        try:
            loaded = board_from_fen(self.fen_var.get())
        except PositionBridgeError as exc:
            messagebox.showerror("Invalid FEN", str(exc))
            self._log(f"FEN import failed: {exc}", "error")
            return
        self.board = loaded
        self.last_move = None
        self.selected_square = None
        self.legal_targets.clear()
        self.move_history.clear()
        self.best_move_uci = None
        self._sync_fen()
        self._draw_board()
        self._set_status(f"Imported FEN · {self._turn_status()}")
        self._log("Position imported from FEN.", "success")
        self._log(self.board.fen(), "muted")

    def copy_fen(self) -> None:
        self._sync_fen()
        self.root.clipboard_clear()
        self.root.clipboard_append(self.board.fen())
        self._log("Current FEN copied to clipboard.", "success")

    def copy_best_move(self) -> None:
        if not self.best_move_uci:
            self._log("No engine move is available to copy yet.", "muted")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(self.best_move_uci)
        self._log(f"Copied UCI move: {self.best_move_uci}", "success")

    # ------------------------------- Terminal -----------------------------
    def _run_command(self, _event: tk.Event | None = None) -> None:
        raw = self.command_var.get().strip()
        self.command_var.set("")
        if not raw:
            return
        self._log(f"> {raw}", "muted")
        parts = raw.split(maxsplit=1)
        command = parts[0].lower()
        argument = parts[1] if len(parts) > 1 else ""

        try:
            if command in ("help", "?"):
                self._show_help()
            elif command in ("new", "reset"):
                self.new_game()
            elif command == "undo":
                self.undo_move()
            elif command == "fen":
                self._log(self.board.fen(), "success")
            elif command == "loadfen":
                if not argument:
                    raise ValueError("Usage: loadfen <FEN>")
                loaded = board_from_fen(argument)
                self.board = loaded
                self.last_move = None
                self.selected_square = None
                self.legal_targets.clear()
                self._sync_fen()
                self._draw_board()
                self._set_status(f"Imported FEN · {self._turn_status()}")
                self._log("FEN loaded.", "success")
            elif command in ("move", "play"):
                if self.search_running:
                    raise ValueError("Wait for the engine search to finish before entering a move.")
                if not argument:
                    raise ValueError("Usage: move <SAN or UCI>")
                move = parse_move(self.board, argument)
                san = self.board.san(move)
                self.board.push(move)
                self.last_move = move
                self.move_history.append(move.uci())
                self._sync_fen()
                self._draw_board()
                self._log(f"Move played: {san} ({move.uci()})", "success")
                self._after_move()
            elif command == "go":
                self.analyze_and_play()
            elif command == "legal":
                legal = [self.board.san(move) for move in self.board.legal_moves]
                self._log("Legal moves: " + (", ".join(legal) if legal else "none"))
            elif command == "status":
                self._log(self._turn_status())
                self._log(f"Check: {self.board.is_check()} | FEN: {self.board.fen()}")
            elif command == "depth":
                value = int(argument)
                if not 1 <= value <= 30:
                    raise ValueError("Depth must be between 1 and 30.")
                self.depth_var.set(str(value))
                self._log(f"Search depth set to {value}.", "success")
            elif command == "time":
                value = float(argument)
                if not 0.05 <= value <= 60:
                    raise ValueError("Time must be between 0.05 and 60 seconds.")
                self.time_var.set(str(value))
                self._log(f"Search time set to {value:.2f}s.", "success")
            elif command == "side":
                side = argument.strip().lower()
                if side not in ("white", "black"):
                    raise ValueError("Usage: side white|black")
                self.side_var.set("White" if side == "white" else "Black")
                self.human_color = chess.WHITE if side == "white" else chess.BLACK
                self.engine_color = not self.human_color
                self._draw_board()
                self.new_game()
            elif command == "copyfen":
                self.copy_fen()
            elif command == "copybest":
                self.copy_best_move()
            else:
                raise ValueError(f"Unknown command: {command}. Type help.")
        except (ValueError, PositionBridgeError, chess.InvalidMoveError, chess.IllegalMoveError) as exc:
            self._log(str(exc), "error")
        except Exception as exc:
            self._log(f"Command failed: {exc}", "error")

    def _show_help(self) -> None:
        commands = [
            "help                    show commands",
            "new                     start a new game",
            "undo                    undo one ply",
            "fen                     print current FEN",
            "loadfen <FEN>           load a position",
            "move <SAN|UCI>          play a legal move (e4 / e2e4)",
            "go                      search and play side-to-move",
            "legal                   list legal SAN moves",
            "status                  show position status",
            "depth <1..30>           set search depth cap",
            "time <0.05..60>         set search time in seconds",
            "side white|black        start a game with selected side",
            "copyfen                 copy current FEN",
            "copybest                copy latest engine UCI move",
        ]
        for line in commands:
            self._log(line, "muted")


def main() -> None:
    root = tk.Tk()
    try:
        ChessAIDesktop(root)
    except Exception as exc:
        messagebox.showerror("CHESS-AI startup error", str(exc))
        raise
    root.mainloop()


if __name__ == "__main__":
    main()
