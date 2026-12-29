# 14 - The Visual Score Rubric

`references/06` §4 carries a binary anti-slop rubric: a screen passes or it does
not. That is the right shape for a gate and the wrong shape for a loop, because
"it looks better now" cannot be acted on twice. A named receptor with a 0-2 score
can: `TYPE-04 went from 1 to 2` is a change you can keep or revert.

## The shape

Six families of eight receptors, each scored 0 (absent or wrong), 1 (present but
weak), 2 (deliberate). Ninety-six points.

| Family | What it decides |
| --- | --- |
| `HIER` hierarchy | what the eye lands on first, and in what order |
| `CONT` contrast | legibility of text, icons and states, including in greyscale |
| `TYPE` typography | faces, sizes, numerals, casing, clipping |
| `AFFD` affordance | it looks usable exactly when it is usable |
| `SPACE` layout | safe area, grid, spacing scale, scaling, overlap |
| `IDEN` identity | a deliberate look instead of an engine's defaults |

The full list is in the tool, not in this file, so it cannot drift from the
scores it validates:

```bash
python3 scripts/godot_visual_score.py --list
python3 scripts/godot_visual_score.py --template > /tmp/scores.json
python3 scripts/godot_visual_score.py --score /tmp/scores.json --min-total 72
```

## Two rules that keep the score honest

1. **Never replace a receptor score with PASS/FAIL, a vibe, or a number out of ten.** If a screen cannot be scored on `CONT-04`, say which receptor could not be judged and why. A blank receptor is not a 2.
2. **A display face never goes on HP, ammo or the timer.** Those are read at speed, in the corner of the eye. Display type there is a `TYPE-02` zero whatever it looks like in a screenshot.

## The loop

```bash
# before the change
python3 scripts/godot_visual_score.py --score before.json --min-total 72
# after
python3 scripts/godot_visual_score.py --compare before.json after.json
```

`--compare` prints every receptor that moved, in both directions, and fails when
the total dropped. A change that improved four receptors and broke two is not an
improvement, and the diff says which two.

A score below 72 is not a ship blocker on its own; it is a statement that the
screen is at about three quarters of what the rubric asks. The gate exists so
that "polish later" has a number attached to it.

## Scoring without a screenshot

The rubric is read from the running game or from a capture, whichever you have.
When the box has no framebuffer, score from `godot_text_verify.py`'s report where
it can answer (`SPACE-05` overlap, `SPACE-07` target size, `TYPE-04` implied
glyph height) and mark the rest as not judged. Do not score a screen you have
not seen.

## Provenance

The idea of scoring a screen on named receptors rather than pass/fail comes from
thedivergentai's `godot-agent-vision` (LGPL-3.0). That package's text, receptor
list and IDs are not ours and are not copied here: this rubric was written for
this skill, with its own families and its own receptor IDs. See `ATTRIBUTION.md`.
