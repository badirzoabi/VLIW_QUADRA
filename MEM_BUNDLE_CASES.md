# QUADRA — Same-bundle LW/SW cases (2026-12-21)

All 16 ways to assign Load(L)/Store(S) to the 4 slots of one bundle, slot
order left to right. "Conflict" only exists when two memory ops in the
bundle actually touch the same/overlapping address -- different addresses
never conflict, in any slot arrangement. The columns below assume the
addresses COULD alias (the packer's worst case when it can't prove
otherwise at compile time).

**Resolved 2026-12-21** (LOG.md; `reports/mem_war_relaxation_study.html`):
all 16 patterns are hardware-correct with zero RTL changes needed. The
packer's `has_bundle_conflict()` (`packer/packer/hazards.py`) now checks
register conflicts only -- there is no packer-owned memory-ordering
restriction left. Verified exhaustively against the real RTL: 64 cases
(16 patterns x 4 address-aliasing degrees) in
`verif/cocotb/test_mem_bundle_matrix.py`, all passing.

Governing rules (same-address same-bundle memory ops), confirmed against
the real hardware's forwarding behavior:
  1. Only the last (highest-slot) SW among those targeting an address
     actually writes memory there.
  2. Every LW gets the value of the nearest PRECEDING SW to the same
     address, if one exists (store-to-load forwarding).
  3. If no preceding SW exists for that load's address, the LW reads
     from memory (the pre-bundle value).
  4. Stores AFTER a load (later slot) never affect that earlier load's
     result, regardless of how many such later stores exist.

| # | Slot0 | Slot1 | Slot2 | Slot3 | Status today | Why | Your resolution |
|---|---|---|---|---|---|---|---|
| 1  | S | S | S | S | Handled | all stores — WAW only, hardware-resolved | Rule 1: last store (slot3) wins if addresses alias. |
| 2  | S | S | S | L | Handled | load is last — no store follows it | Rule 2/3: L@3 forwards from nearest preceding aliasing store (S@2, else S@1, else S@0), or memory if none alias. |
| 3  | S | S | L | S | Handled | L@2 precedes S@3 (WAR) | Rule 4: S@3 can't affect L@2. L@2 resolves via rule 2/3 against S@0/S@1 only. S@3 then applies per rule 1 against any earlier aliasing store. |
| 4  | S | S | L | L | Handled | both loads last — no store follows either | Rule 2/3 independently for L@2 and L@3 against S@0/S@1. |
| 5  | S | L | S | S | Handled | L@1 precedes S@2, S@3 (WAR) | Rule 4: S@2, S@3 can't affect L@1. L@1 resolves via rule 2/3 against S@0 only. S@2/S@3 resolve via rule 1 between themselves. |
| 6  | S | L | S | L | Handled | L@1 precedes S@2 (WAR) | Rule 4 for L@1 vs S@2 (forwards from S@0 only, rule 2/3). L@3 forwards from nearest preceding aliasing store: S@2 if it aliases, else S@0 (rule 2). |
| 7  | S | L | L | S | Handled | L@1, L@2 precede S@3 (WAR) | Rule 4: S@3 can't affect L@1 or L@2. Both forward from S@0 only (rule 2/3), since no store sits between them. |
| 8  | S | L | L | L | Handled | one store first, loads only after | Each load forwards from S@0 if aliasing, else memory (rule 2/3). |
| 9  | L | S | S | S | Handled | L@0 precedes S@1, S@2, S@3 (WAR) | Rule 3: no preceding store exists for L@0 — it always reads memory, unaffected by any later store (rule 4). S@1-S@3 resolve among themselves via rule 1. |
| 10 | L | S | S | L | Handled | L@0 precedes S@1, S@2 (WAR) | L@0 reads memory (rule 3/4). L@3 forwards from nearest preceding aliasing store: S@2, else S@1 (rule 2). |
| 11 | L | S | L | S | Handled | L@0 precedes S@1; L@2 precedes S@3 (WAR) | L@0 reads memory (rule 3/4). L@2 forwards from S@1 only (rule 2), unaffected by S@3 (rule 4). |
| 12 | L | S | L | L | Handled | L@0 precedes S@1 (WAR) | L@0 reads memory (rule 3/4). L@2 and L@3 each forward from S@1 if aliasing, else memory (rule 2/3). |
| 13 | L | L | S | S | Handled | L@0, L@1 precede S@2, S@3 (WAR) | Both L@0 and L@1 read memory — no preceding store exists for either (rule 3), unaffected by S@2/S@3 (rule 4). S@2/S@3 resolve via rule 1. |
| 14 | L | L | S | L | Handled | L@0, L@1 precede S@2 (WAR) | L@0, L@1 read memory (rule 3/4). L@3 forwards from S@2 if aliasing, else memory (rule 2/3). |
| 15 | L | L | L | S | Handled | L@0, L@1, L@2 precede S@3 (WAR) | All three loads read memory — no preceding store exists for any of them (rule 3), and S@3 can't affect any of them (rule 4). |
| 16 | L | L | L | L | Handled | all loads — never conflicts | No stores in this pattern; every load reads memory (rule 3), trivially. |

Context: `LOG.md` 2026-12-20 first verified (via the real RTL, through the
actual MEM/WB pipeline register, not just the bare `quadra_mem.sv` output
wire) that the WAR case is hardware-correct -- the load commits the
pre-bundle value, same posedge, regardless of the later store. That
finding, plus the four governing rules above (derived by hand and
cross-checked against `resolve_byte()`'s existing nearest-preceding-
store-wins logic), led directly to the 2026-12-21 relaxation: the packer
check was removed outright rather than loosened, and the removal was
validated against all 16 patterns x 4 aliasing degrees in the real RTL
(64/64 passing, `verif/cocotb/test_mem_bundle_matrix.py`).
