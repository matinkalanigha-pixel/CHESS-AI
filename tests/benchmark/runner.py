import argparse
import json
import time

from pathlib import Path
from datetime import datetime, timezone

import chess

from tests.benchmark.positions import POSITIONS
from chess_ai.engine.search import search_best_move


ROOT = Path(__file__).resolve().parents[2]

REPORT_DIR = ROOT / "logs" / "benchmark"


def run_position(position, depth, time_limit):

    board = chess.Board(position["fen"])

    start = time.monotonic()

    result = search_best_move(
        board,
        max_depth=depth,
        time_limit=time_limit
    )

    elapsed = time.monotonic() - start

    move = result.move

    legal = (
        move is not None
        and move in board.legal_moves
    )

    passed = legal

    if legal:

        if position["test"] == "mate_in_one":

            board.push(move)
            passed = board.is_checkmate()

        elif position["test"] == "check_evasion":

            board.push(move)
            passed = not board.is_check()

    nps = (
        result.nodes / elapsed
        if elapsed > 0
        else 0
    )

    return {
        "name": position["name"],
        "category": position["category"],
        "test": position["test"],
        "passed": passed,
        "move": move.uci() if move else None,
        "score": result.score,
        "depth": result.depth,
        "nodes": result.nodes,
        "nps": round(nps),
        "elapsed": round(elapsed, 4),
        "tt_hits": result.tt_hits,
        "cutoffs": result.cutoffs,
        "lmr_reductions": result.lmr_reductions,
        "null_move_prunes": result.null_move_prunes,
        "aspiration_researches": result.aspiration_researches,
        "timed_out": result.timed_out
    }


def run_benchmark(depth, time_limit):

    results = []

    print("\n======================================")
    print("          CHESS-AI BENCHMARK")
    print("======================================")

    print("Maximum depth:", depth)
    print("Time per position:", time_limit, "seconds")

    for index, position in enumerate(POSITIONS, 1):

        print("\n--------------------------------------")
        print(f"[{index}/{len(POSITIONS)}] {position['name']}")
        print("--------------------------------------")

        result = run_position(
            position,
            depth,
            time_limit
        )

        results.append(result)

        print("Category:", result["category"])
        print("Best move:", result["move"])
        print("Evaluation:", result["score"])
        print("Depth:", result["depth"])
        print("Nodes:", result["nodes"])
        print("NPS:", result["nps"])
        print("Time:", result["elapsed"])
        print("TT Hits:", result["tt_hits"])
        print("Cutoffs:", result["cutoffs"])
        print("LMR reductions:", result["lmr_reductions"])
        print("Null-move prunes:", result["null_move_prunes"])
        print("Aspiration re-searches:", result["aspiration_researches"])
        print("Timed out:", result["timed_out"])

        print(
            "RESULT:",
            "PASS" if result["passed"] else "FAIL"
        )

    passed = sum(
        1 for result in results
        if result["passed"]
    )

    total = len(results)

    report = {
        "project": "CHESS-AI",
        "timestamp": datetime.now(
            timezone.utc
        ).isoformat(),
        "max_depth": depth,
        "time_limit": time_limit,
        "passed": passed,
        "total": total,
        "success_rate": round(
            passed / total * 100,
            2
        ),
        "results": results
    }

    REPORT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    filename = (
        "benchmark_"
        + datetime.now().strftime("%Y%m%d_%H%M%S")
        + ".json"
    )

    report_path = REPORT_DIR / filename

    with open(
        report_path,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            report,
            file,
            indent=4,
            ensure_ascii=False
        )

    print("\n======================================")
    print("          BENCHMARK SUMMARY")
    print("======================================")

    print(f"Passed: {passed}/{total}")

    print(
        "Success rate:",
        report["success_rate"],
        "%"
    )

    print("Report:", report_path)

    print("======================================")

    return report


def main():

    parser = argparse.ArgumentParser(
        description="CHESS-AI Benchmark System"
    )

    parser.add_argument(
        "--depth",
        type=int,
        default=6
    )

    parser.add_argument(
        "--time",
        type=float,
        default=2.0
    )

    args = parser.parse_args()

    if args.depth < 1:
        parser.error("Depth must be positive")

    if args.time <= 0:
        parser.error("Time must be positive")

    run_benchmark(
        depth=args.depth,
        time_limit=args.time
    )


if __name__ == "__main__":
    main()
