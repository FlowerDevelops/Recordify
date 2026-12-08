#!/usr/bin/env python3
"""Analyse Recordify sessions and suggest practice-bot randomness values.

The recorder writes one JSON object per client tick to ``ticks.jsonl`` and a
``session.json`` next to it. This script uses only the Python standard library,
so it runs anywhere without installing packages.

Examples
--------
    python3 tools/analyze.py ~/.minecraft/config/recordify/sessions
    python3 tools/analyze.py ~/.minecraft/config/recordify/sessions/20261208-193000-Flower
    python3 tools/analyze.py session-a session-b --json > stats.json

The suggestions are deliberately conservative. They are starting points fitted
from one or two sessions, not a replacement for testing the bot in a fight.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any, Iterable


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def find_session_dirs(paths: Iterable[str]) -> list[Path]:
    found: list[Path] = []
    for raw in paths:
        path = Path(raw).expanduser()
        if not path.exists():
            print(f"warning: {path} does not exist", file=sys.stderr)
            continue
        if path.is_file():
            if path.name == "ticks.jsonl":
                found.append(path.parent)
            else:
                print(f"warning: {path} is not a ticks.jsonl file", file=sys.stderr)
            continue
        if (path / "ticks.jsonl").is_file():
            found.append(path)
            continue
        # A parent directory such as config/recordify/sessions.
        for child in sorted(path.iterdir()):
            if child.is_dir() and (child / "ticks.jsonl").is_file():
                found.append(child)
    # Remove duplicates while keeping order.
    unique: list[Path] = []
    seen: set[Path] = set()
    for session in found:
        resolved = session.resolve()
        if resolved not in seen:
            seen.add(resolved)
            unique.append(session)
    return unique


def load_session(directory: Path) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    meta_path = directory / "session.json"
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            print(f"warning: could not read {meta_path}: {error}", file=sys.stderr)
    ticks: list[dict[str, Any]] = []
    with (directory / "ticks.jsonl").open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                ticks.append(json.loads(line))
            except json.JSONDecodeError as error:
                print(
                    f"warning: {directory.name} line {line_number} is not JSON: {error}",
                    file=sys.stderr,
                )
    return {"path": directory, "meta": meta, "ticks": ticks}


# ---------------------------------------------------------------------------
# Small statistics helpers
# ---------------------------------------------------------------------------


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = max(0.0, min(1.0, fraction)) * (len(ordered) - 1)
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else float("nan")


def stdev(values: list[float]) -> float:
    return statistics.pstdev(values) if len(values) > 1 else 0.0


def median(values: list[float]) -> float:
    return statistics.median(values) if values else float("nan")


def number(value: float | None, digits: int = 2) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "--"
    return f"{value:.{digits}f}"


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def round_to(value: float, digits: int = 2) -> float:
    return round(value + 0.0, digits)


def distributions(values: list[float]) -> dict[str, float]:
    if not values:
        return {}
    return {
        "count": len(values),
        "mean": round_to(mean(values), 3),
        "median": round_to(median(values), 3),
        "sd": round_to(stdev(values), 3),
        "p10": round_to(percentile(values, 0.10), 3),
        "p90": round_to(percentile(values, 0.90), 3),
        "p99": round_to(percentile(values, 0.99), 3),
        "max": round_to(max(values), 3),
    }


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------


def analyse_session(session: dict[str, Any]) -> dict[str, Any]:
    ticks: list[dict[str, Any]] = session["ticks"]
    meta: dict[str, Any] = session["meta"]
    if not ticks:
        return {"name": session["path"].name, "empty": True, "meta": meta}

    first_t = ticks[0].get("t", 0)
    last_t = ticks[-1].get("t", first_t)
    first_ms = ticks[0].get("ms", 0)
    last_ms = ticks[-1].get("ms", first_ms)
    duration_ms = max(1, last_ms - first_ms)
    duration_s = duration_ms / 1000.0

    by_tick = {int(tick.get("t", index)): tick for index, tick in enumerate(ticks)}

    # ---- rotation ---------------------------------------------------------
    aiming_yaw: list[float] = []
    aiming_pitch: list[float] = []
    idle_yaw: list[float] = []
    idle_pitch: list[float] = []
    aiming_tick_count = 0
    idle_tick_count = 0
    for tick in ticks:
        if tick.get("gui"):
            continue
        yaw_delta = abs(float(tick.get("dYaw", 0.0)))
        pitch_delta = abs(float(tick.get("dPitch", 0.0)))
        if tick.get("target"):
            aiming_tick_count += 1
            aiming_yaw.append(yaw_delta)
            aiming_pitch.append(pitch_delta)
        else:
            idle_tick_count += 1
            idle_yaw.append(yaw_delta)
            idle_pitch.append(pitch_delta)

    # ---- attacks ----------------------------------------------------------
    attacks: list[dict[str, Any]] = []
    for tick in ticks:
        for attack in tick.get("attacks", []) or []:
            attack = dict(attack)
            attack["t"] = int(tick.get("t", 0))
            attacks.append(attack)
    attacks.sort(key=lambda attack: attack["t"])

    attack_ticks = [attack["t"] for attack in attacks]
    attack_intervals = [
        later - earlier
        for earlier, later in zip(attack_ticks, attack_ticks[1:])
        if 0 < later - earlier <= 40
    ]
    charges = [float(a.get("charge", 0.0)) for a in attacks if "charge" in a]
    distances_at_attack = [float(a.get("distance", 0.0)) for a in attacks if "distance" in a]
    aim_errors_at_attack = [
        math.hypot(float(a.get("aimYawError", 0.0)), float(a.get("aimPitchError", 0.0)))
        for a in attacks
        if "aimYawError" in a
    ]
    crit_attacks = sum(1 for a in attacks if a.get("crit"))
    sprinting_attacks = sum(1 for a in attacks if a.get("sprinting"))

    # ---- target episodes and reaction time ---------------------------------
    episodes: list[tuple[int, int, int]] = []  # target id, start tick, end tick
    current_id: int | None = None
    start = first_t
    for tick in ticks:
        target = tick.get("target") or {}
        target_id = target.get("id")
        tick_number = int(tick.get("t", 0))
        if target_id is None:
            if current_id is not None:
                episodes.append((current_id, start, tick_number - 1))
                current_id = None
        elif target_id != current_id:
            if current_id is not None:
                episodes.append((current_id, start, tick_number - 1))
            current_id = int(target_id)
            start = tick_number
    if current_id is not None:
        episodes.append((current_id, start, last_t))

    attacks_by_target: dict[int, list[int]] = {}
    for attack in attacks:
        target_id = attack.get("targetId")
        if target_id is not None:
            attacks_by_target.setdefault(int(target_id), []).append(attack["t"])

    reaction_ticks: list[float] = []
    for target_id, episode_start, episode_end in episodes:
        # Ignore a session that begins with a target already in view.
        if episode_start <= first_t:
            continue
        for attack_tick in attacks_by_target.get(target_id, []):
            if episode_start <= attack_tick <= episode_end + 2:
                reaction_ticks.append(float(attack_tick - episode_start))
                break

    # Hurt -> next attack.
    hurt_reaction_ticks: list[float] = []
    hurt_last_tick: int | None = None
    previous_hurt = 0
    for tick in ticks:
        hurt = int(tick.get("hurtTime", 0))
        tick_number = int(tick.get("t", 0))
        if hurt > 0 and previous_hurt <= 0:
            hurt_last_tick = tick_number
        previous_hurt = hurt
        if hurt_last_tick is not None and tick_number > hurt_last_tick:
            if attack_ticks and any(hurt_last_tick <= value <= hurt_last_tick + 20 for value in attack_ticks):
                next_attack = min(value for value in attack_ticks if value >= hurt_last_tick)
                if next_attack - hurt_last_tick <= 20:
                    hurt_reaction_ticks.append(float(next_attack - hurt_last_tick))
                hurt_last_tick = None
            elif tick_number - hurt_last_tick > 20:
                hurt_last_tick = None

    # ---- sprint resets -----------------------------------------------------
    sprint_off_after_attack: list[float] = []
    for attack in attacks:
        if not attack.get("sprinting"):
            continue
        attack_tick = attack["t"]
        for offset in range(1, 7):
            sample = by_tick.get(attack_tick + offset)
            if sample is None:
                break
            if not sample.get("sprinting"):
                sprint_off_after_attack.append(float(offset))
                break

    # ---- movement / strafing ----------------------------------------------
    strafe_runs: list[int] = []
    direction_changes = 0
    current_strafe = 0
    run_length = 0
    movement_ticks = 0
    strafing_movement_ticks = 0
    sprint_ticks = 0
    target_ticks = 0
    jump_presses = 0
    previous_jump = False
    for tick in ticks:
        if tick.get("gui"):
            continue
        keys = tick.get("keys") or {}
        moving = bool(keys.get("f") or keys.get("b") or keys.get("l") or keys.get("r"))
        if not moving:
            continue
        movement_ticks += 1
        strafe = 1 if keys.get("l") else (-1 if keys.get("r") else 0)
        if strafe != 0:
            strafing_movement_ticks += 1
        if strafe != current_strafe:
            if current_strafe != 0 and run_length > 0:
                strafe_runs.append(run_length)
            if current_strafe != 0 and strafe != 0 and strafe != current_strafe:
                direction_changes += 1
            current_strafe = strafe
            run_length = 0
        run_length += 1

        if tick.get("target"):
            target_ticks += 1
            if tick.get("sprinting"):
                sprint_ticks += 1

        jump = bool(keys.get("jump"))
        if jump and not previous_jump:
            jump_presses += 1
        previous_jump = jump
    if current_strafe != 0 and run_length > 0:
        strafe_runs.append(run_length)

    # ---- estimated hit rate ------------------------------------------------
    health_by_target: dict[int, list[tuple[int, float]]] = {}
    for tick in ticks:
        target = tick.get("target") or {}
        target_id = target.get("id")
        if target_id is None or "health" not in target:
            continue
        health_by_target.setdefault(int(target_id), []).append(
            (int(tick.get("t", 0)), float(target["health"]))
        )

    damage_events: list[tuple[int, int]] = []  # target id, tick of health drop
    for target_id, samples in health_by_target.items():
        for (earlier_tick, earlier_health), (later_tick, later_health) in zip(samples, samples[1:]):
            if earlier_health - later_health > 0.05:
                damage_events.append((target_id, later_tick))

    hit_attacks = 0
    measured_attacks = 0
    for attack in attacks:
        target_id = attack.get("targetId")
        if target_id is None or int(target_id) not in health_by_target:
            continue
        measured_attacks += 1
        attack_tick = attack["t"]
        if any(
            event_target == int(target_id) and attack_tick <= event_tick <= attack_tick + 3
            for event_target, event_tick in damage_events
        ):
            hit_attacks += 1

    # ---- target mix --------------------------------------------------------
    target_names: dict[str, int] = {}
    for tick in ticks:
        target = tick.get("target") or {}
        name = target.get("name")
        if name:
            target_names[name] = target_names.get(name, 0) + 1

    per_minute = 60_000.0 / duration_ms
    stats: dict[str, Any] = {
        "name": session["path"].name,
        "empty": False,
        "meta": meta,
        "ticks": len(ticks),
        "duration_s": round_to(duration_s, 2),
        "tps": round_to(len(ticks) / duration_s, 2) if duration_s > 0 else 0.0,
        "aiming_ticks": aiming_tick_count,
        "idle_ticks": idle_tick_count,
        "rotation": {
            "aiming_yaw_abs_deg_per_tick": distributions(aiming_yaw),
            "aiming_pitch_abs_deg_per_tick": distributions(aiming_pitch),
            "idle_yaw_abs_deg_per_tick": distributions(idle_yaw),
            "idle_pitch_abs_deg_per_tick": distributions(idle_pitch),
        },
        "reaction_ticks": distributions(reaction_ticks),
        "hurt_reaction_ticks": distributions(hurt_reaction_ticks),
        "attacks": {
            "count": len(attacks),
            "per_second": round_to(len(attacks) * per_minute / 60.0, 3),
            "interval_ticks": distributions([float(v) for v in attack_intervals]),
            "charge": distributions(charges),
            "aim_error_deg": distributions(aim_errors_at_attack),
            "distance": distributions(distances_at_attack),
            "crit_fraction": round_to(crit_attacks / len(attacks), 3) if attacks else 0.0,
            "sprint_fraction": round_to(sprinting_attacks / len(attacks), 3) if attacks else 0.0,
            "estimated_hit_rate": (
                round_to(hit_attacks / measured_attacks, 3) if measured_attacks else None
            ),
        },
        "sprint_reset_ticks": distributions(sprint_off_after_attack),
        "strafe": {
            "movement_ticks": movement_ticks,
            "strafing_fraction": (
                round_to(strafing_movement_ticks / movement_ticks, 3) if movement_ticks else 0.0
            ),
            "direction_changes": direction_changes,
            "run_length_ticks": distributions([float(v) for v in strafe_runs]),
        },
        "sprint_fraction_in_fight": (
            round_to(sprint_ticks / target_ticks, 3) if target_ticks else 0.0
        ),
        "jumps_per_minute": round_to(jump_presses * per_minute, 2),
        "targets": target_names,
    }
    return stats


def suggest(stats: dict[str, Any]) -> dict[str, Any]:
    """Turn session statistics into conservative BotConfig starting values."""
    suggestions: dict[str, Any] = {}

    reaction = stats.get("reaction_ticks") or {}
    if reaction.get("count", 0) >= 3:
        suggestions["reactionTimeTicks"] = round_to(clamp(reaction["median"], 0.0, 12.0), 2)
        suggestions["reactionTimeVariance"] = round_to(clamp(reaction["sd"], 0.0, 8.0), 2)
        slow = 0.0
        if reaction.get("p90", 0.0) > reaction.get("median", 0.0) + 1.0:
            slow = 12.0
        suggestions["reactionHesitationChance"] = round_to(clamp(slow, 0.0, 50.0), 1)

    attacks = stats.get("attacks") or {}
    charge = attacks.get("charge") or {}
    if charge.get("count", 0) >= 3:
        suggestions["attackChargeThreshold"] = round_to(clamp(charge["p10"], 0.91, 1.0), 3)
    aim_error = attacks.get("aim_error_deg") or {}
    if aim_error.get("count", 0) >= 3:
        suggestions["attackAimTolerance"] = round_to(clamp(aim_error["p90"] + 1.0, 0.5, 20.0), 2)
    interval = attacks.get("interval_ticks") or {}
    if interval.get("count", 0) >= 4 and interval.get("median", 0.0) > 0:
        # How often the human takes noticeably longer than their normal cadence.
        long_share = 0.0
        if interval.get("p90", 0.0) > interval["median"] * 1.5:
            long_share = 10.0
        suggestions["attackHesitationChance"] = round_to(clamp(long_share, 0.0, 30.0), 1)
    crit = attacks.get("crit_fraction")
    if crit is not None and attacks.get("count", 0) >= 5:
        suggestions["critChance"] = round_to(clamp(crit * 100.0, 0.0, 100.0), 1)
    distance = attacks.get("distance") or {}
    if distance.get("count", 0) >= 3:
        suggestions["idealSpacing"] = round_to(clamp(distance["median"], 1.0, 4.0), 2)

    reset = stats.get("sprint_reset_ticks") or {}
    if reset.get("count", 0) >= 2:
        suggestions["sprintResetTicks"] = int(clamp(round(reset["median"]), 1, 20))

    strafe = stats.get("strafe") or {}
    run_length = strafe.get("run_length_ticks") or {}
    if run_length.get("count", 0) >= 3:
        suggestions["strafeChangeTicks"] = int(clamp(round(run_length["median"]), 2, 100))

    return suggestions


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


def print_session(stats: dict[str, Any]) -> None:
    print("=" * 72)
    if stats.get("empty"):
        print(f"Session {stats['name']}: no ticks recorded")
        return
    meta = stats.get("meta") or {}
    print(f"Session: {stats['name']}")
    if meta:
        print(
            f"  player={meta.get('player', '?')}  server={meta.get('server', '?')}  "
            f"minecraft={meta.get('minecraft', '?')}"
        )
        if meta.get("startedAt"):
            print(f"  started={meta['startedAt']}  ended={meta.get('endedAt', 'in progress')}")
    print(
        f"  {stats['ticks']} ticks  {stats['duration_s']}s  "
        f"{stats['tps']} tps  aiming={stats['aiming_ticks']} ticks"
    )

    rotation = stats["rotation"]
    for label, key in (
        ("Aim rotation yaw", "aiming_yaw_abs_deg_per_tick"),
        ("Aim rotation pitch", "aiming_pitch_abs_deg_per_tick"),
        ("Idle yaw", "idle_yaw_abs_deg_per_tick"),
        ("Idle pitch", "idle_pitch_abs_deg_per_tick"),
    ):
        data = rotation[key]
        if data:
            print(
                f"  {label:<20} median {number(data['median'])}  "
                f"p90 {number(data['p90'])}  p99 {number(data['p99'])}  "
                f"max {number(data['max'])} deg/tick"
            )

    for label, key in (
        ("React: new target -> hit", "reaction_ticks"),
        ("React: hurt -> next hit", "hurt_reaction_ticks"),
    ):
        data = stats[key]
        if data:
            print(
                f"  {label:<25} median {number(data['median'], 1)} ticks  "
                f"sd {number(data['sd'], 1)}  p90 {number(data['p90'], 1)}  n={data['count']}"
            )
        else:
            print(f"  {label:<25} no samples")

    attacks = stats["attacks"]
    print(f"  Attacks: {attacks['count']} ({number(attacks['per_second'])}/s)")
    for label, key, unit in (
        ("Attack interval", "interval_ticks", "ticks"),
        ("Charge at attack", "charge", ""),
        ("Aim error at attack", "aim_error_deg", "deg"),
        ("Distance at attack", "distance", "blocks"),
    ):
        data = attacks[key]
        if data:
            print(
                f"  {label:<22} median {number(data['median'])}  "
                f"p10 {number(data['p10'])}  p90 {number(data['p90'])}  {unit}"
            )
    print(
        f"  Crit attacks: {number(attacks['crit_fraction'] * 100.0, 1)}%   "
        f"Sprint attacks: {number(attacks['sprint_fraction'] * 100.0, 1)}%   "
        f"Estimated hit rate: "
        + (
            f"{number(attacks['estimated_hit_rate'] * 100.0, 1)}%"
            if attacks.get("estimated_hit_rate") is not None
            else "--"
        )
    )

    reset = stats["sprint_reset_ticks"]
    if reset:
        print(
            f"  Sprint reset delay: median {number(reset['median'], 1)} ticks  "
            f"p90 {number(reset['p90'], 1)}  n={reset['count']}"
        )
    strafe = stats["strafe"]
    run_length = strafe["run_length_ticks"]
    if run_length:
        print(
            f"  Strafe run length: median {number(run_length['median'], 1)} ticks  "
            f"p90 {number(run_length['p90'], 1)}  changes={strafe['direction_changes']}  "
            f"strafe {number(strafe['strafing_fraction'] * 100.0, 1)}% of movement"
        )
    print(
        f"  Sprinting while a target is visible: "
        f"{number(stats['sprint_fraction_in_fight'] * 100.0, 1)}%   "
        f"Jumps/min: {number(stats['jumps_per_minute'], 1)}"
    )
    if stats.get("targets"):
        top = sorted(stats["targets"].items(), key=lambda item: item[1], reverse=True)[:5]
        print("  Targets: " + ", ".join(f"{name} ({count})" for name, count in top))


def print_suggestions(suggestions: dict[str, Any], session_count: int) -> None:
    print("=" * 72)
    print(f"Suggested script-pvp.json values (from {session_count} session(s))")
    print("-" * 72)
    if not suggestions:
        print("Not enough data for suggestions. Record at least 2-3 minutes of real fights.")
        return
    lines = [f'  "{key}": {json.dumps(value)},' for key, value in suggestions.items()]
    print("\n".join(lines))
    print()
    print("Copy the values you want into config/script-pvp.json, then test them in a fight.")
    print("Small sessions are noisy; prefer 2-3 minutes of ordinary, varied fighting.")


def aggregate(sessions: list[dict[str, Any]]) -> dict[str, Any]:
    """Combine per-session raw samples for a pooled suggestion."""
    combined: dict[str, list[float]] = {
        "reaction": [],
        "hurt_reaction": [],
        "charge": [],
        "aim_error": [],
        "interval": [],
        "distance": [],
        "sprint_reset": [],
        "strafe_run": [],
    }
    crit_attacks = 0
    total_attacks = 0
    for stats in sessions:
        if stats.get("empty"):
            continue
        # Per-session distributions lose the raw samples, so we re-read the
        # original tick data in analyse_all for a pooled view.
        attacks = stats["attacks"]
        total_attacks += attacks["count"]
        crit_attacks += round(attacks["crit_fraction"] * attacks["count"])
    return {
        "sessions": len(sessions),
        "attacks": total_attacks,
        "crit_fraction": round_to(crit_attacks / total_attacks, 3) if total_attacks else 0.0,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Analyse Recordify sessions and suggest bot randomness values.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "paths",
        nargs="+",
        help="Session directories, ticks.jsonl files, or a parent sessions directory.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable JSON instead of the text report.",
    )
    parser.add_argument(
        "--no-suggestions",
        action="store_true",
        help="Only print the statistics.",
    )
    args = parser.parse_args(argv)

    directories = find_session_dirs(args.paths)
    if not directories:
        print("No sessions found. Pass a session folder or recordify/sessions.", file=sys.stderr)
        return 1

    loaded = [load_session(directory) for directory in directories]
    analyses = [analyse_session(session) for session in loaded]
    non_empty = [stats for stats in analyses if not stats.get("empty")]

    suggestions: dict[str, Any] = {}
    if non_empty:
        # Recompute a pooled suggestion from the per-session numbers by using
        # the median of the per-session suggested values. This avoids storing
        # every raw sample twice and is stable for the small session counts
        # this tool is expected to see.
        per_session = [suggest(stats) for stats in non_empty]
        all_keys: set[str] = set()
        for item in per_session:
            all_keys.update(item.keys())
        for key in sorted(all_keys):
            values = [item[key] for item in per_session if key in item]
            if not values:
                continue
            if isinstance(values[0], int):
                suggestions[key] = int(round(median(values)))
            else:
                suggestions[key] = round_to(median(values), 3)

    if args.json:
        output = {
            "sessions": analyses,
            "suggestions": suggestions,
            "aggregate": aggregate(analyses),
        }
        print(json.dumps(output, indent=2))
        return 0

    for stats in analyses:
        print_session(stats)
    if not args.no_suggestions:
        print_suggestions(suggestions, len(non_empty))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
