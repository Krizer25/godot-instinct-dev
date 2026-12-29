# 08 - Deep Logic Debugging & Adversarial State Auditor

Syntax checks and unit tests only prove that the happy path does not crash. Real game-breaking bugs live in **state collisions**, **broken conservation laws**, **causal chains**, and **multi-peer race conditions**.

Whenever you are asked to debug a game, audit game logic, or finish a major milestone, run this **5-Step Deep Logic Audit** systematically.

## Step 1: Run the Static Logic & State-Flow Scanner First

Before reading thousands of lines manually, map every high-risk logic surface automatically:

```bash
python3 scripts/godot_logic_audit.py . --strict
```

Inspect the four outputs:
- **Unguarded Inputs**: Any key/action handler without a state check (`dead`, `in_menu`, `paused`, `busy`).
- **Resource Conservation Risks**: Any `+=` on fuel, ore, money, HP, ammo, or braces inside input/RPC/process paths without a cost, cooldown, or clamp.
- **RPC Authority Map**: Every `@rpc("any_peer")` handler missing `is_server()` or `get_remote_sender_id()`.
- **End-State Map**: Every line that triggers win, escape, death, respawn, or scene change.

## Step 2: Build the State-Transition Matrix ("What if X happens while in State Y?")

Do not trace only the intended sequence. For every major player/game state (`IDLE`, `MOVING`, `MINING`, `CARRYING`, `SHOP/UI`, `LADDER/LIFT`, `FALLING/DEAD`, `EXTRACTING`, `DISCONNECTING`), mentally execute every possible trigger against it:

| Trigger / Action | What MUST happen in invalid states? | Classic Bug to Hunt |
| --- | --- | --- |
| Spam action key (`R`, `E`, `F`, `Click`) 20x/sec | Blocked by cooldown, cost, or state lock | Free refill faster than drain; double-spending or double-pickup |
| Open Shop / Upgrade UI during active hazard or fall | Blocked or cleanly cancels hazard | UI traps player or steals mouse capture mid-action |
| Fall into pit / Die / Respawn | Deducts penalty or resets position cleanly; NEVER triggers win | Fall/team-wipe falls through to `end_run(true)` = accidental victory |
| Disconnect / Reconnect mid-action | Cleans up held items, locks, and peers; returns client to menu | Ghost item lock, stuck door, or client segfault |
| Press Interact while carrying max weight or wrong tool | Clear refusal feedback; state unchanged | Softlock or silent failure with no HUD message |

**Rule**: For every action `A` and every state `S`, explicitly ask: *"If the player is in `S` and triggers `A`, what line of code stops it, and what exact state do all variables end up in?"*

## Step 3: Check Conservation & Economy Invariants ("Can anything be created from thin air?")

List every scarce resource in the game (`fuel`, `ore`, `money`, `items`, `braces`, `charges`). For each one, verify:

1. **Zero-sum transfers**: When Peer A gives resource `X` to Peer B, verify `A.x -= amount` AND `B.x += amount` happen atomically on the host, clamped to `min(amount, A.x, B.max_x - B.x)`.
2. **Duplicate-role exploit test**: Simulate **2+ players picking the same role** (e.g. 2 Fixers, 2 Haulers). Can they ping-pong a buff or refill each other to generate infinite net resource?
3. **First-upgrade payoff check**: Verify that buying Tier 1 -> Tier 2 immediately unlocks the promised threshold on the first purchase (no dead upgrade tiers).
4. **Death/Respawn loot conservation**: When a player falls or respawns, verify their carried loot goes to an explicit, deterministic place (kept, dropped at safe anchor, or lost by design) — never silently erased by a respawn teleport.

## Step 4: Trace Multi-Peer Race Conditions ("What if Peer 2 does it, or both at once?")

For every interactive mechanic (doors, pickups, crafting, refilling, placing braces, buying upgrades), trace the full path **as Client (Peer 2)**:

1. Does Peer 2's input actually send an `s_*` RPC?
2. Does the Host resolve `var sender_id := multiplayer.get_remote_sender_id()` and look up `players[sender_id]` instead of reading local host variables?
3. **Same-tick race**: What if Peer 1 and Peer 2 click the same ground ore or chest on the exact same physics tick? The host must check `if not item.exists or item.claimed: return` and mark `item.claimed = true` before awarding it.
4. **Client UI sync**: After the host broadcasts `c_*`, does Peer 2's HUD update immediately (not just on `_ready()`)?

## Step 5: Wire Runtime Invariants (`invariant_monitor.gd`) & Write Targeted Regression Tests

Drop `assets/templates/invariant_monitor.gd` into your headless test harness (or debug build) to continuously verify invariants during seeded fuzz runs:

```gdscript
# snippet: members monitor, players, run_won helpers all_players_dead
monitor.register_invariant("fuel_in_bounds", func() -> String:
	for p in players.values():
		if p.fuel < 0.0 or p.fuel > p.max_fuel + 0.01:
			return "Peer %d fuel out of bounds: %.2f" % [p.id, p.fuel]
	return ""
)
monitor.register_invariant("no_win_while_dead", func() -> String:
	if run_won and all_players_dead():
		return "Run marked won while all players are dead!"
	return ""
)
```

For every bug you find, write a dedicated regression test under `tests/` that reproduces the exact sequence (`If A -> B -> C`), confirm it fails before your fix, apply the fix, and confirm it passes after.

## Deep Logic Audit Report Format

When presenting logic debugging results to the user, structure every finding cleanly:

- **[P0 / P1 / P2] Short Bug Title** (`path/to/file.gd:line`)
  - **What-If Sequence**: Exact chain of events (`If Peer 2 does X while in state Y...`)
  - **Actual vs. Expected**: What the code currently does vs. what the game rules require
  - **Root Cause**: The exact missing guard, wrong variable, or broken branch
  - **Fix & Regression Test**: Exact change applied and test name verifying it
