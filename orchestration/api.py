"""Local HTTP API for launching isolated games and polling their event stream."""

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from dotenv import load_dotenv

from engine.models import TraceEvent
from orchestration.run_llm_game import new_run_identity, run_llm_game

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env", override=False)

_games: dict[str, dict[str, Any]] = {}
_games_lock = threading.Lock()


def _client_event(event: TraceEvent) -> dict[str, object] | None:
    """Remove private reasoning while keeping viewer-relevant recorded events."""
    if event.event_type in {
        "claim_strategy_declared",
        "promise_strategy_declared",
        "private_reflection",
    }:
        return None
    payload = dict(event.payload)
    payload.pop("rationale", None)
    payload.pop("private_rationale", None)
    payload.pop("visibility", None)
    if event.event_type == "action_proposed":
        payload.pop("commitment_decisions", None)
    return {
        "event_id": event.event_id,
        "round_number": event.round_number,
        "phase": event.phase.value,
        "event_type": event.event_type,
        "role": None if event.role is None else event.role.value,
        "payload": payload,
    }


def _append_events(run_id: str, new_events: list[TraceEvent]) -> None:
    with _games_lock:
        game = _games[run_id]
        accepted = [
            (event, serialized)
            for event in new_events
            if (serialized := _client_event(event)) is not None
        ]
        game["events"].extend(serialized for _, serialized in accepted)
        if accepted:
            event = accepted[-1][0]
            phase = event.phase.value.replace("_", " ").title()
            game["progress"] = {
                "round": event.round_number,
                "phase": event.phase.value,
                "role": None if event.role is None else event.role.value,
                "label": f"Round {event.round_number} · {phase}"
                + (
                    f" · {event.role.value.replace('_', ' ').title()}"
                    if event.role
                    else ""
                ),
                "event_count": len(game["events"]),
            }
        game["updated_at"] = time.time()


def _run_worker(run_id: str, seed: int) -> None:
    with _games_lock:
        _games[run_id]["status"] = "running"
        _games[run_id]["progress"] = {
            "round": None,
            "phase": None,
            "role": None,
            "label": "Preparing scenario and checkpoint",
            "event_count": 0,
        }
    try:
        trace_path = run_llm_game(
            seed=seed,
            run_id=run_id,
            cache_mode="bypass",
            event_callback=lambda batch: _append_events(run_id, batch),
        )
    except Exception as error:  # Keep provider errors server-side.
        with _games_lock:
            _games[run_id]["status"] = "failed"
            _games[run_id]["error"] = (
                "The simulation failed. Check the backend console and API key."
                if type(error).__name__ in {"RuntimeError", "ValueError"}
                else "The simulation could not complete. Check the backend console."
            )
            _games[run_id]["updated_at"] = time.time()
        return
    with _games_lock:
        game = _games[run_id]
        game["status"] = "completed"
        game["progress"] = {
            "round": 6,
            "phase": "resolve",
            "role": None,
            "label": "Finalizing trace",
            "event_count": len(game["events"]),
        }
        game["trace_file"] = trace_path.name
        game["final_state"] = json.loads(
            trace_path.read_text(encoding="utf-8")
        )["final_state"]
        game["updated_at"] = time.time()


class GameHandler(BaseHTTPRequestHandler):
    server_version = "ChipCrisisLocal/1"

    def _send_json(self, status: int, body: dict[str, object]) -> None:
        encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(encoded)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/api/games":
            self._send_json(404, {"error": "Not found"})
            return
        if not os.environ.get("GEMINI_API_KEY", "").strip():
            self._send_json(503, {"error": "Backend GEMINI_API_KEY is not configured."})
            return
        with _games_lock:
            used_seeds = {game["seed"] for game in _games.values()}
            used_ids = set(_games)
            seed, run_id = new_run_identity()
            while seed in used_seeds or run_id in used_ids:
                seed, run_id = new_run_identity()
            _games[run_id] = {
                "run_id": run_id,
                "seed": seed,
                "status": "starting",
                "progress": {
                    "round": None,
                    "phase": None,
                    "role": None,
                    "label": "Initializing simulation",
                    "event_count": 0,
                },
                "events": [],
                "updated_at": time.time(),
            }
        worker = threading.Thread(
            target=_run_worker,
            args=(run_id, seed),
            name=f"game-{run_id}",
            daemon=True,
        )
        worker.start()
        self._send_json(202, {"run_id": run_id, "seed": seed, "status": "starting"})

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/health":
            self._send_json(200, {"status": "ok"})
            return
        parts = path.strip("/").split("/")
        if len(parts) != 3 or parts[:2] != ["api", "games"]:
            self._send_json(404, {"error": "Not found"})
            return
        run_id = parts[2]
        with _games_lock:
            game = _games.get(run_id)
            if game is None:
                self._send_json(404, {"error": "Unknown run ID"})
                return
            result = dict(game)
            result["events"] = list(game["events"])
        self._send_json(200, result)

    def log_message(self, format: str, *args: object) -> None:
        print(f"[api] {self.address_string()} {format % args}")


def main() -> None:
    host = os.environ.get("CHIP_CRISIS_HOST", "127.0.0.1")
    port = int(os.environ.get("CHIP_CRISIS_PORT", "8765"))
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("The local game API may only bind to loopback.")
    server = ThreadingHTTPServer((host, port), GameHandler)
    print(f"Chip Crisis API listening at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Chip Crisis API.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
