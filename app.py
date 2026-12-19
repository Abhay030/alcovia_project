"""Entry point: python app.py [--host 127.0.0.1] [--port 8000]

Environment variables HOST, PORT, ALCOVIA_DATA_DIR and ACTIONS_LOG_PATH are
honoured as defaults so the service can be started with one command.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from alcovia.server import create_server

ROOT = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser(description="Alcovia assistant tool-layer service")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    parser.add_argument("--data-dir", default=os.environ.get("ALCOVIA_DATA_DIR", str(ROOT / "data")))
    parser.add_argument(
        "--log-path", default=os.environ.get("ACTIONS_LOG_PATH", str(ROOT / "actions_log.jsonl"))
    )
    options = parser.parse_args()

    server = create_server(
        options.host, options.port, Path(options.data_dir), Path(options.log_path)
    )
    host, port = server.server_address[:2]
    print(f"Alcovia tools listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
