# Where each technique came from

This file records, for every improvement in this package, which project the idea
or code came from, under which licence, and what was taken. It is provenance, not
a licence: this repository has no licence file, by the owner's decision, and
nothing here grants rights in this package.

Rules this file exists to keep:

- MIT sources may be adapted, with the copyright and permission notice kept (they are below).
- **LGPL-3.0** sources may not be copied or turned into a derivative. Their technique is described here in our own words and reimplemented from the description.
- Sources with **no licence** contribute nothing: no text, no code, no rule table. A technique learned from reading an unlicensed file is not a thing this package carries.

## The ten improvements

| # | Technique | Source | Licence | What we took | Our files |
|---|---|---|---|---|---|
| 1 | Exact API lookup from the installed engine | [EL4CTEO/godot-skills `skills/godot-core/scripts/api_lookup.py`](https://github.com/EL4CTEO/godot-skills/blob/main/skills/godot-core/scripts/api_lookup.py) | MIT | The method: dump `extension_api.json` once, cache it, query it by class and member, suggest near names on a miss. Written again for 4.3, with a probe for the with-docs flag and a version stamp. No code copied. | `scripts/godot_api_lookup.py` |
| 2 | Scanner for symbols newer than the pinned engine | [EL4CTEO/godot-skills `skills/godot-migration/scripts/migrate_scan.py`](https://github.com/EL4CTEO/godot-skills/blob/main/skills/godot-migration/scripts/migrate_scan.py) | MIT | The shape: a rules table of (id, severity, extensions, regex, fix) walked over `.gd/.tscn/.tres/project.godot`. Our table hunts post-4.3 code instead of Godot 3 code. No code copied. | `scripts/godot_version_scan.py` |
| 3 | Compile gate on every code block | [EL4CTEO/godot-skills `tests/test_snippets.py`](https://github.com/EL4CTEO/godot-skills/blob/main/tests/test_snippets.py) | MIT | The idea of extracting fenced blocks into a fixture project and parsing them, with a skip directive for examples that must stay broken. Our version adds a static pass that works without an engine. No code copied. | `tests/test_snippets.py` |
| 4 | Verification without a screen | [haxqer/godot-skill `references/automation_api.md`](https://github.com/haxqer/godot-skill/blob/main/skill/godot/references/automation_api.md) | MIT | The idea of reading the tree, the layout and the spatial relationships as text and asserting on them before any image is taken. Our report format, probe script and assertions are ours. No code copied. | `assets/templates/text_report_probe.gd`, `scripts/godot_text_verify.py`, `references/12-verification-without-a-screen.md` |
| 5 | Framebuffer probe before any screenshot gate | [haxqer/godot-skill `scripts/confirm_framebuffer.sh`](https://github.com/haxqer/godot-skill/blob/main/scripts/confirm_framebuffer.sh) | MIT | The idea of a tiny render whose only job is to prove a framebuffer exists, and a loud SKIP when it does not. Ours renders a two-colour fixture and reads the pixels back with the existing PNG decoder. No code copied. | `scripts/godot_framebuffer_probe.py`, `godot_verify.py --framebuffer-probe` |
| 6 | Skill lint: budget, links, script contracts | [EL4CTEO/godot-skills `tools/validate_skills.py`](https://github.com/EL4CTEO/godot-skills/blob/main/tools/validate_skills.py), [jame581/GodotPrompter `scripts/validate-skills.mjs`](https://github.com/jame581/GodotPrompter/blob/master/scripts/validate-skills.mjs) | MIT | The checks: frontmatter, name matches the directory, description length, SKILL.md line and byte caps, per-reference token budget, relative links resolve, every script has a usage block. Our thresholds and the version-marker check are ours. No code copied. | `tools/validate_skill.py` |
| 7 | Trigger evals with near-misses | [gamedev-skills/awesome-gamedev-agent-skills `evals/triggers.json`, `scripts/run-trigger-evals.py`](https://github.com/gamedev-skills/awesome-gamedev-agent-skills/tree/main/evals) | Apache-2.0 | The four prompt kinds (should, near-miss, combo, none) and the rule that a set with too few shoulds or no near-miss is not an eval. The 42 prompts are written here, for this skill, and are not copied. | `evals/triggers.json`, `scripts/run_trigger_evals.py` |
| 8 | Blind playtest by a clean subagent | [kotaroyamazaki/godot-agent-kit `skills/playtest/SKILL.md`](https://github.com/kotaroyamazaki/godot-agent-kit/blob/main/skills/playtest/SKILL.md) | MIT | The idea of staging a copy with nothing that names the game, briefing a player who is told nothing, and recording rounds so the second can be compared with the first. Our staging rules, brief and record format are ours. No code copied. | `scripts/godot_playtest_kit.py`, `references/13-blind-playtest.md` |
| 9 | Visual review as named scores, not pass/fail | [thedivergentai/Game-Dev-Agentic-Skills `skills/godot-agent-vision`](https://github.com/thedivergentai/Game-Dev-Agentic-Skills/tree/main/skills/godot-agent-vision) | **LGPL-3.0** | **Idea only.** Scoring a screen on named receptors with a numeric scale, and refusing to replace that score with a pass/fail or a vibe. Their text, their receptor list and their IDs are not used: the six families and 48 receptors here were written for this package. Nothing from that repository is copied or adapted. | `scripts/godot_visual_score.py`, `references/14-visual-score-rubric.md` |
| 10 | Session card and inline version markers | [jame581/GodotPrompter `hooks/hooks.json`, `skills/using-godot-prompter/SKILL.md`](https://github.com/jame581/GodotPrompter/blob/master/hooks/hooks.json) | MIT | The idea of one small marked region injected at session start, sliced from the file rather than copied, and of marking each newer-engine fact inline where it is used. Our card, its budget tool and our `[4.4+]`-style markers are ours. No code copied. | `SESSION_CARD.md`, `tools/session_card.py`, markers across `SKILL.md` and `references/` |

## Not used

These were read while surveying and contribute nothing to this package:

- `marceloeatworld/godot-ai-skill`, `Yuki001/game-dev-skills`, `bullish0x/GameStudio`, `Lvc1o/agent-skills-public`: no licence file. No text, code or rule table was taken from any of them.
- `thedivergentai/Game-Dev-Agentic-Skills`: LGPL-3.0. Only the technique in row 9, reimplemented from the description.

## MIT notices

The following notice applies to each MIT-licensed source above, with the
copyright line of the source it belongs to.

### EL4CTEO/godot-skills (rows 1, 2, 3, 6)

```
MIT License

Copyright (c) 2026 EL4CTEO

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### haxqer/godot-skill (rows 4, 5)

```
MIT License

Copyright (c) 2026 Qian Xiao

[Same MIT permission text as above.]
```

### jame581/GodotPrompter (rows 6, 10)

```
MIT License

Copyright (c) 2026 GodotPrompter Contributors

[Same MIT permission text as above.]
```

### kotaroyamazaki/godot-agent-kit (row 8)

```
MIT License

Copyright (c) 2026 Kotaro Yamazaki

[Same MIT permission text as above.]
```

## Apache-2.0 notice

Row 7 follows the approach of `gamedev-skills/awesome-gamedev-agent-skills`,
licensed under the Apache License, Version 2.0. No file from that repository is
included here; the eval prompts and the scoring script were written for this
package. Apache-2.0 requires no notice for an approach that is not copied, and
this paragraph is here so a reader can see that the question was asked.

## LGPL-3.0 statement

Row 9 follows an idea from a repository licensed under the GNU Lesser General
Public License, version 3. No source file, text, receptor list, identifier or
other expressive content from that repository appears in this package, and this
package is not a derivative work of it. The rubric in `references/14` and the
receptor table in `scripts/godot_visual_score.py` were written independently from
the published description of the technique.
