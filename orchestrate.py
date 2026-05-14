#!/usr/bin/env python3
"""
orchestrate.py — Closed-loop LUFS targeting for Reaper.

Reads spec.yaml, measures current LUFS per track via ReaScript,
adjusts faders to hit targets, loops until convergence or max passes.

Requires:
- Reaper running with a project open
- SWS extension installed (for NF_AnalyzeTakeLoudness2)
- Lua scripts installed in Reaper's Scripts/lufs-target/ directory
"""

import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

# --- Config ---

MAX_PASSES = 5
POLL_INTERVAL = 1.0  # seconds to wait for Reaper to execute script
POLL_TIMEOUT = 30.0  # max seconds to wait for result file update

REAPER_PATHS = {
    "Darwin": "/Applications/REAPER.app/Contents/MacOS/REAPER",
    "Windows": r"C:\Program Files\REAPER (x64)\reaper.exe",
    "Linux": "reaper",
}

# --- Logging ---

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("run.log", mode="a"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("lufs-target")


def get_reaper_path() -> str:
    system = platform.system()
    path = REAPER_PATHS.get(system)
    if not path:
        log.error("Unsupported platform: %s", system)
        sys.exit(1)
    if not os.path.exists(path):
        log.error("Reaper not found at %s", path)
        sys.exit(1)
    return path


def get_reaper_scripts_dir() -> Path:
    """Find Reaper's resource/Scripts directory."""
    system = platform.system()
    if system == "Darwin":
        base = Path.home() / "Library" / "Application Support" / "REAPER"
    elif system == "Windows":
        base = Path(os.environ.get("APPDATA", "")) / "REAPER"
    else:
        base = Path.home() / ".config" / "REAPER"

    scripts_dir = base / "Scripts" / "lufs-target"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    return scripts_dir


def setup_scripts(scripts_dir: Path) -> None:
    """Copy Lua scripts and ensure tmp/ dir exists."""
    src_dir = Path(__file__).parent
    for script in ["measure.lua", "adjust.lua"]:
        src = src_dir / script
        dst = scripts_dir / script
        if not src.exists():
            log.error("Missing script: %s", src)
            sys.exit(1)
        shutil.copy2(src, dst)
        log.info("Installed %s → %s", script, dst)

    tmp_dir = scripts_dir / "tmp"
    tmp_dir.mkdir(exist_ok=True)
    return tmp_dir


def write_args(tmp_dir: Path, args: dict) -> None:
    args_file = tmp_dir / "args.json"
    tmp_file = tmp_dir / ".args.json.tmp"
    tmp_file.write_text(json.dumps(args), encoding="utf-8")
    tmp_file.replace(args_file)


def read_result(tmp_dir: Path, expect_after: float) -> dict:
    """Poll for result.json to be updated after expect_after timestamp."""
    result_file = tmp_dir / "result.json"
    deadline = time.time() + POLL_TIMEOUT

    while time.time() < deadline:
        if result_file.exists() and result_file.stat().st_mtime > expect_after:
            try:
                data = json.loads(result_file.read_text(encoding="utf-8"))
                return data
            except (OSError, json.JSONDecodeError):
                pass
        time.sleep(POLL_INTERVAL)

    return {"error": f"Timeout waiting for result after {POLL_TIMEOUT}s"}


def run_reaper_script(reaper_path: str, script_path: Path, tmp_dir: Path, args: dict) -> dict:
    """Execute a Lua script in Reaper and return parsed result."""
    write_args(tmp_dir, args)

    # Clear old result
    result_file = tmp_dir / "result.json"
    if result_file.exists():
        result_file.unlink()

    before = time.time()

    # Try CLI invocation — sends script to running Reaper instance
    try:
        subprocess.run(
            [reaper_path, "-nosplash", "-nonewinst", "-script", str(script_path)],
            timeout=10,
            capture_output=True,
        )
    except subprocess.TimeoutExpired:
        # Expected: Reaper CLI may not return immediately
        pass
    except FileNotFoundError:
        return {"error": f"Reaper executable not found: {reaper_path}"}

    return read_result(tmp_dir, before)


def load_spec(spec_path: str) -> list[dict]:
    with open(spec_path, encoding="utf-8") as f:
        spec = yaml.safe_load(f)
    if not isinstance(spec, dict):
        log.error("Spec file must contain a YAML mapping")
        sys.exit(1)
    targets = spec.get("targets", [])
    if not isinstance(targets, list):
        log.error("'targets' must be a list")
        sys.exit(1)
    if not targets:
        log.error("No targets in spec file")
        sys.exit(1)
    for t in targets:
        if "track" not in t or "lufs" not in t:
            log.error("Each target needs 'track' and 'lufs' fields")
            sys.exit(1)
        t.setdefault("tolerance", 0.5)
    return targets


def main():
    spec_path = sys.argv[1] if len(sys.argv) > 1 else "spec.yaml"
    log.info("=== LUFS Targeting Session Start ===")
    log.info("Spec: %s", spec_path)

    targets = load_spec(spec_path)
    reaper_path = get_reaper_path()
    scripts_dir = get_reaper_scripts_dir()
    tmp_dir = setup_scripts(scripts_dir)

    measure_script = scripts_dir / "measure.lua"
    adjust_script = scripts_dir / "adjust.lua"

    results = []

    for target in targets:
        track_name = target["track"]
        target_lufs = target["lufs"]
        tolerance = target["tolerance"]
        status = "FAILED"
        achieved = None

        log.info("--- Track: %s | Target: %.1f LUFS (±%.1f) ---", track_name, target_lufs, tolerance)

        for pass_num in range(1, MAX_PASSES + 1):
            log.info("Pass %d/%d for '%s'", pass_num, MAX_PASSES, track_name)

            # Measure
            measurement = run_reaper_script(
                reaper_path, measure_script, tmp_dir, {"track": track_name}
            )

            if "error" in measurement:
                log.error("Measure error: %s", measurement["error"])
                break

            current_lufs = measurement["lufs_current"]
            fader_db = measurement["fader_db"]
            log.info("Measured: %.1f LUFS (fader: %.2f dB)", current_lufs, fader_db)

            delta = target_lufs - current_lufs
            achieved = current_lufs

            if abs(delta) <= tolerance:
                status = "CONVERGED"
                log.info("CONVERGED — %.1f LUFS (delta: %.2f, within ±%.1f)", current_lufs, delta, tolerance)
                break

            log.info("Delta: %.2f dB — adjusting fader", delta)

            # Adjust
            adjustment = run_reaper_script(
                reaper_path, adjust_script, tmp_dir, {"track": track_name, "delta_db": round(delta, 2)}
            )

            if "error" in adjustment:
                log.error("Adjust error: %s", adjustment["error"])
                break

            log.info("Fader adjusted to %.2f dB (by %.2f dB)", adjustment["fader_db_new"], adjustment["adjusted_by"])

        if status != "CONVERGED":
            log.warning("FAILED to converge '%s' after %d passes", track_name, MAX_PASSES)

        results.append({
            "track": track_name,
            "target": target_lufs,
            "achieved": achieved,
            "status": status,
        })

    # Write report
    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "passes": MAX_PASSES,
        "results": results,
    }

    report_path = "session_report.json"
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    log.info("=== Session Complete ===")
    log.info("Report: %s", report_path)

    # Summary
    converged = sum(1 for r in results if r["status"] == "CONVERGED")
    log.info("Results: %d/%d converged", converged, len(results))

    for r in results:
        icon = "OK" if r["status"] == "CONVERGED" else "FAIL"
        log.info("  [%s] %s: target=%.1f, achieved=%s", icon, r["track"], r["target"],
                 f"{r['achieved']:.1f}" if r["achieved"] is not None else "N/A")


if __name__ == "__main__":
    main()
