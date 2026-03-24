# Reaper LUFS Target

Closed-loop automation that reads a YAML spec of loudness targets, measures current LUFS in a Reaper session, adjusts faders to hit targets, and loops until convergence.

## Prerequisites

- **Reaper** installed and running with a project open
- **SWS Extension** installed ([download](https://www.sws-extension.org/)) — required for `NF_AnalyzeTakeLoudness2`
- **Python 3.6+** with `pyyaml` (`pip install pyyaml`)

## Setup

1. Clone/copy this directory
2. Install Python dependency:
   ```
   pip install pyyaml
   ```
3. Edit `spec.yaml` to match your session's track names and desired LUFS targets

## Usage

With Reaper open and your project loaded:

```
python orchestrate.py
```

Or with a custom spec:

```
python orchestrate.py my_spec.yaml
```

## What happens

1. The orchestrator copies the Lua scripts into Reaper's Scripts directory
2. For each track in the spec:
   - Measures current integrated LUFS via SWS loudness analysis
   - Calculates the dB delta needed
   - Adjusts the track fader by that delta
   - Re-measures to verify
   - Loops up to 5 passes or until within tolerance
3. Writes `session_report.json` with results
4. Logs every action to `run.log`

## Spec format

```yaml
targets:
  - track: "Kick"        # Exact track name in Reaper
    lufs: -18             # Target integrated LUFS
    tolerance: 0.5        # Acceptable +/- range (default: 0.5)
```

## Output

- `session_report.json` — per-track convergence results
- `run.log` — timestamped log of every measurement and adjustment

## Constraints

- Only adjusts faders — never touches plugin parameters
- Only touches tracks listed in the spec
- Max 5 passes per track — marks as FAILED if not converged
- Tolerance is symmetric (±)

## How IPC works

Reaper's CLI doesn't pipe stdout from ReaScripts back to the caller. Instead:

1. Python writes args to a temp JSON file in Reaper's Scripts directory
2. Python tells Reaper to run the Lua script via CLI
3. Lua reads args, does work, writes result to a temp JSON file
4. Python polls for the result file

This is reliable across macOS, Windows, and Linux.
