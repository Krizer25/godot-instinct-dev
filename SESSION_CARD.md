# Session card

<!-- SESSION-CARD-START -->
**Read this first, and again after any compaction.** Godot 4.3 is the pin: guard a newer API at runtime, never with a literal.

## Situation -> where to look

| Situation | Go to |
| --- | --- |
| A signature you are not certain of | `scripts/godot_api_lookup.py Node3D.look_at` |
| "It will not parse", or an odd symbol | `scripts/godot_version_scan.py <project> --strict` |
| Looks wrong, no idea why | `references/11`: read the pixel, name the light |
| Lighting and atmosphere | `references/09` |
| Logic, RPC races, reset state | `references/08`, `scripts/godot_logic_audit.py` |
| Co-op behaviour | `references/05`, `scripts/godot_coop_qa.py` |
| No GPU on this box | `scripts/godot_framebuffer_probe.py`, `scripts/godot_text_verify.py` |
| Flat and lifeless, not broken | `references/14`, `scripts/godot_visual_score.py` |
| Before a handover | `RELEASE_HANDOVER.md` and the commit it names |

## Red flags - you are talking yourself into it

| You think | What is actually true |
| --- | --- |
| "Exit 0, so it passed" | Godot exits 0 after `SCRIPT ERROR:`. Scan the output. |
| "I know `CharacterBody3D`" | Knowing the class is not knowing the pattern. Look it up. |
| "The test calls the API, so it works" | The player presses a key. Drive the key. |
| "It looks fine from here" | Crop it until the object fills 60 percent, or it is not verified. |
| "The frame is empty but the run succeeded" | No framebuffer, no proof. Probe it first. |
| "I will mention the missing part later" | Write MISSING in the handover now, not later. |
| "Close enough to the number in the reference" | Run the gate and paste its output. |
<!-- SESSION-CARD-END -->
