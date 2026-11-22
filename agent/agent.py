#!/usr/bin/env python3
"""
PulseBox Laptop Agent (Phase 5)
Outbound telemetry and command daemon with zero listening ports.
"""

import argparse
import json
import logging
import os
import signal
import sys
from pathlib import Path
from typing import Optional
from client import AgentClient

def setup_logging(log_file_path: Optional[str] = None):
    """Configures logging to file and console without secrets."""
    handlers = [logging.StreamHandler(sys.stdout)]
    if log_file_path:
        log_path = Path(log_file_path)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(str(log_path), encoding="utf-8"))

    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s",
        handlers=handlers
    )

def load_config(config_path: Path) -> dict:
    if not config_path.exists():
        example_path = config_path.parent / "config.example.json"
        raise FileNotFoundError(
            f"Agent configuration file '{config_path}' not found.\n"
            f"Copy '{example_path}' to '{config_path}' and configure your projects."
        )

    with open(config_path, "r", encoding="utf-8") as f:
        return json.load(f)

def main():
    parser = argparse.ArgumentParser(description="PulseBox Laptop Agent Daemon (Phase 5)")
    parser.add_argument(
        "--config",
        "-c",
        type=str,
        default=str(Path(__file__).parent / "config.json"),
        help="Path to agent config.json (default: agent/config.json)"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run agent in dry-run mode: git push operations will test remote connectivity without updating remote refs"
    )
    args = parser.parse_args()

    config_file = Path(args.config)
    try:
        config = load_config(config_file)
    except Exception as e:
        print(f"[FATAL] {e}", file=sys.stderr)
        sys.exit(1)

    log_file = config.get("log_file", "agent.log")
    if not Path(log_file).is_absolute():
        log_file = str(config_file.parent / log_file)
    setup_logging(log_file)

    logger = logging.getLogger("pulsebox.agent")
    logger.info("==================================================")
    logger.info("⚡ PulseBox Laptop Agent (Phase 5)")
    logger.info(f"   Backend: {config.get('backend_url')}")
    logger.info(f"   Projects: {list(config.get('projects', {}).keys())}")
    logger.info(f"   Snapshot Uncommitted: {config.get('snapshot_uncommitted', False)}")
    logger.info(f"   Idle Threshold: {config.get('idle_threshold_seconds', 300)}s")
    logger.info("==================================================")

    backend_url = config.get("backend_url", "ws://127.0.0.1:5001/ws/agent")
    agent_token = config.get("agent_token", "")
    if not agent_token:
        agent_token = os.getenv("AGENT_TOKEN", "")

    if not agent_token:
        logger.error("AGENT_TOKEN is not configured in config.json or environment!")
        sys.exit(1)

    client = AgentClient(
        backend_url=backend_url,
        agent_token=agent_token,
        whitelist=config.get("projects", {}),
        snapshot_uncommitted=config.get("snapshot_uncommitted", False),
        idle_threshold_seconds=config.get("idle_threshold_seconds", 300),
        poll_interval_seconds=config.get("poll_interval_seconds", 5.0),
        heartbeat_interval_seconds=config.get("heartbeat_interval_seconds", 10.0),
        agent_id=config.get("agent_id", "laptop-agent"),
        dry_run=args.dry_run or config.get("dry_run", False)
    )

    def sig_handler(sig, frame):
        logger.info(f"Received signal {sig}, terminating agent...")
        client.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, sig_handler)
    signal.signal(signal.SIGTERM, sig_handler)

    client.start(blocking=True)

if __name__ == "__main__":
    main()
