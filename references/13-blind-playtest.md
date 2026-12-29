# 13 - The Blind Playtest

The 2-minute checklist in `references/06` asks the owner to sit down and play.
He is the worst person to ask: he knows the controls, the shop is where he put
it, and "the prompt is obvious" because he wrote the prompt. A fresh reader with
none of that finds the real legibility problems, because the only thing they can
use is the screen.

## The three rules

1. **The copy carries nothing.** No README, no docs, no journal, no handover, and
   the project name replaced with a neutral label. `stage` does this.
2. **The brief says nothing.** How to run it, what to press, what to report. No
   genre, no goal, no controls list, no hint about the shop.
3. **Each round gets a fresh reader.** The player who just learned the game is no
   longer blind. Round 2 with the same player measures memory, not legibility.

## Run it

```bash
python3 scripts/godot_playtest_kit.py stage . --out /tmp/playtest/g1
python3 scripts/godot_playtest_kit.py brief /tmp/playtest/g1 --round 1
# give the blind player the brief and the staged path, nothing else
python3 scripts/godot_playtest_kit.py record docs/playtests/01.md --round 1 --lost 4 --notes-file /tmp/notes.md
python3 scripts/godot_playtest_kit.py compare docs/playtests --strict
```

`stage` strips `README*`, every `.md`, `docs/`, `CLAUDE.md`, `AGENTS.md`,
`GAME_LOOP_JOURNAL.md`, `RELEASE_HANDOVER.md`, `.git` and `.godot`, then rewrites
`config/name` in the staged `project.godot`. It prints what it stripped, so the
strip is evidence rather than a claim.

## What counts as a lost place

One moment where the player did not know what to do next, or could not read what
the screen was telling them. That is the number. Not "how fun was it", not a
rating out of ten: a count of the places the screen failed to explain itself.

Record each press as `key -> expected -> happened`. That shape is what turns a
round into a fix: "E on the crate: expected pick up, happened nothing" is a bug
report, and "the crate needs a prompt" is a design note.

## The gate

Round 2 must lose fewer places than round 1. `compare --strict` fails when a
later round lost the same number or more, because a fix that did not reduce the
count did not fix the legibility problem. The table it prints is the whole
history of the game's readability in one screen.

## Running it with a subagent

A cheap model works, and it is the better player: it will not fill gaps with
knowledge it does not have. Give it the staged path, the brief, and a screenshot
tool. Ask for the press-by-press record and the count. Do not give it the
repository, the docs, or the conversation that produced the game.

## What this is not

- It is not a balance test. A blind player cannot tell you the economy is wrong.
- It is not a substitute for the pixel gates: it finds what a person cannot read, not what a shader got wrong.
- One round proves nothing on its own. The value is the trend across rounds.
