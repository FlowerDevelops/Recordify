# Recordify

A client-side Fabric recorder for **legitimate** sword PvP input. It writes one
JSON object per client tick so the randomness of the Script PVP practice bot can
be fitted to how a real human actually aims, reacts and clicks.

Recordify only *observes* the local client. It does not send packets, change
reach, modify cooldowns, spoof rotations or alter any gameplay value. The output
stays on your disk until you choose to share the session folder.

## Requirements

- Minecraft `26.3`
- Fabric Loader `0.20.1` or newer
- Fabric API `0.169.0+26.3` or newer
- Java 25

## Build

```bash
export JAVA_HOME=/path/to/java-25
./gradlew build --no-daemon
```

The mod jar is written to `build/libs/recordify-1.0.0.jar`. Drop it and Fabric
API into `.minecraft/mods/`.

## Recording a session

1. Join a practice server or a world where you normally fight.
2. Make sure the **Script PVP bot is OFF** (`R` by default). If the bot is
   driving the player, the recording contains bot input, not human input.
   Recordify prints a warning on start when the `script-pvp` mod is loaded.
3. Press `F7` (rebindable in **Options → Controls → Recordify**).
   A red `● REC` indicator appears in the top-right corner.
4. Fight normally for at least 2-3 minutes. Vary the fights: clean sword
   trades, missed hits, jump crits, sprint resets, retreats and target swaps all
   make the data more useful.
5. Press `F7` again to stop. Recordify also stops automatically when you
   disconnect so a session never silently continues on another server.

Each session is saved under:

```
.minecraft/config/recordify/sessions/<yyyyMMdd-HHmmss>-<player>/
├── session.json   # metadata, start/stop time, player, server, tick count
└── ticks.jsonl    # one JSON object per client tick
```

The folder is plain text. You can inspect it, compress it, or upload it manually.
Do not commit real sessions to a public repository; they contain your play
patterns and player name.

## What is recorded

`ticks.jsonl` has one object per client tick (about 20 per second):

| Field | Meaning |
| --- | --- |
| `t`, `ms` | Tick index and milliseconds since the session started |
| `yaw`, `pitch`, `dYaw`, `dPitch` | View angles and their per-tick deltas |
| `yawSpeed`, `pitchSpeed` | Angular speed in degrees per second |
| `keys` | `f`/`b`/`l`/`r` movement, `jump`, `shift`, `sprint`, `attack`, `use` |
| `pos`, `vel`, `onGround`, `sprinting`, `inWater` | Local movement state |
| `hurtTime`, `health`, `fallDistance` | Local combat state |
| `charge` | Vanilla attack-strength scale at the end of the tick |
| `usingItem`, `gui` | Item use and whether a screen was open |
| `target` | Crosshair entity geometry: id, type, name, health, distance, hitbox distance, aim error, relative position, bounding-box size, hurt time, ground and sprint state |
| `attacks` | Exact swings captured this tick: target, charge, distance, sprint, fall distance, crit flag and aim error at the moment of the swing |

Attacks are captured with a mixin on `MultiPlayerGameMode.attack(Player, Entity)`
rather than inferred from the attack key, so holding the mouse button and
actually swinging are distinct events. The mixin does not cancel or modify the
call; it only copies the state before vanilla runs.

No chat, no packets and no server data are recorded. Rotation is read from the
normal client player fields, which is exactly what the vanilla movement packet
would send.

## Analyse a session

The analyzer uses only the Python standard library:

```bash
python3 tools/analyze.py .minecraft/config/recordify/sessions
python3 tools/analyze.py path/to/session-folder
python3 tools/analyze.py session-a session-b --json > stats.json
```

It prints rotation-speed distributions, reaction times, attack cadence, charge
at attack, aim error at attack, sprint-reset delays, strafe run lengths, jump
rate, crit share and an estimated hit rate, followed by suggested values for
`config/script-pvp.json`:

```json
{
  "reactionTimeTicks": 4.0,
  "reactionTimeVariance": 1.2,
  "attackChargeThreshold": 0.94,
  "attackAimTolerance": 6.5,
  "strafeChangeTicks": 8,
  "critChance": 25.0,
  "idealSpacing": 2.6
}
```

Treat the suggestions as starting points, not gospel. One short session is
noisy; two or three minutes of varied fighting is a better fit, and the values
should still be tested in an actual fight.

## Notes and limitations

- Sampling is once per client tick, not per frame. That is enough for 1.9 sword
  PvP and keeps files small (roughly 1-2 MB per minute).
- Raw hardware mouse deltas are not exposed by the client, so mouse movement is
  derived from the per-tick yaw/pitch change.
- A session records what the client saw, including server lag. Rejected hits or
  rubber-banding show up in the data as they happened.
- The mod is client-only and has no server entrypoint.

## License

CC0-1.0. See `LICENSE`.
