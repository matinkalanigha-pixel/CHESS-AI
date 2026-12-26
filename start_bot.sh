#!/usr/bin/env bash

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT" || exit 1

if [[ -x "$ROOT/.venv/bin/python" ]]; then
    PYTHON="$ROOT/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    PYTHON="$(command -v python3)"
else
    echo "[FATAL] Python 3 was not found."
    exit 1
fi

export PYTHONPATH="$ROOT/src:$ROOT${PYTHONPATH:+:$PYTHONPATH}"

pause_menu() {
    echo
    read -r -p "Press Enter to return to the menu..." _
}

run_script() {
    local script="$1"
    shift

    if [[ ! -f "$ROOT/$script" ]]; then
        echo "[ERROR] File not found: $script"
        return 1
    fi

    echo
    echo "[START] $script"
    echo "=========================================="

    "$PYTHON" "$ROOT/$script" "$@"
    local status=$?

    if [[ $status -eq 0 ]]; then
        echo
        echo "[SUCCESS] Program finished."
    else
        echo
        echo "[ERROR] Program exited with status $status."
    fi

    return "$status"
}

run_full_tests() {
    echo
    echo "========== PYTHON SYNTAX CHECK =========="

    "$PYTHON" -m compileall -q src scripts tests
    local compile_status=$?

    if [[ $compile_status -ne 0 ]]; then
        echo "[FAILED] Python syntax check."
        return "$compile_status"
    fi

    echo "[PASSED] All Python files compiled."

    echo
    echo "========== FULL UNIT TEST SUITE =========="

    "$PYTHON" -m unittest discover \
        -s tests \
        -p "test_*.py" \
        -v

    local test_status=$?

    if [[ $test_status -eq 0 ]]; then
        echo
        echo "[PASSED] Full unit test suite."
    else
        echo
        echo "[FAILED] Unit tests returned status $test_status."
    fi

    return "$test_status"
}

while true; do
    if [[ -t 1 ]] && command -v clear >/dev/null 2>&1; then
        clear
    fi

    echo "=========================================="
    echo "              CHESS-AI"
    echo "=========================================="
    echo
    echo "  [1] Start Lichess Bot"
    echo "  [2] Challenge Online Bot"
    echo "  [3] Open Desktop GUI"
    echo "  [4] Run Full System Tests"
    echo "  [5] Exit"
    echo
    echo "=========================================="

    read -r -p "Select: " choice || {
        echo
        echo "Input closed. CHESS-AI stopped."
        exit 0
    }

    case "$choice" in
        1)
            run_script "scripts/run_lichess_bot.py"
            pause_menu
            ;;
        2)
            run_script "scripts/challenge_online_bot.py"
            pause_menu
            ;;
        3)
            if ! "$PYTHON" -c "import tkinter, chess" >/dev/null 2>&1; then
                echo "[ERROR] tkinter or python-chess is unavailable."
            else
                run_script "src/chess_ai/gui/desktop.py"
            fi
            pause_menu
            ;;
        4)
            run_full_tests
            pause_menu
            ;;
        5)
            echo
            echo "CHESS-AI closed."
            exit 0
            ;;
        *)
            echo
            echo "[ERROR] Invalid selection: $choice"
            pause_menu
            ;;
    esac
done
