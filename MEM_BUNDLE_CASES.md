# QUADRA — Same-bundle LW/SW cases (2026-12-21)

All 16 ways to assign Load(L)/Store(S) to the 4 slots of one bundle, slot
order left to right. "Conflict" only exists when two memory ops in the
bundle actually touch the same/overlapping address -- different addresses
never conflict, in any slot arrangement. The columns below assume the
addresses COULD alias (the packer's worst case when it can't prove
otherwise at compile time).

Current packer rule (`packer/packer/hazards.py`, `has_bundle_conflict()`):
forbids a STORE joining a bundle that already has an earlier-slot LOAD to
a possibly-aliasing address (same-bundle WAR). Everything else (WAW,
RAW/store-then-load, load+load) is hardware-resolved regardless of
address.

Fill in the "Your resolution" column for any case you can solve (e.g. "WAR
is already hardware-correct per LOG.md 2026-12-20 -- relax the check",
"can't be fixed, must split", "needs a new forwarding path", etc.) and hand
it back.

| # | Slot0 | Slot1 | Slot2 | Slot3 | Status today | Why | Your resolution |
|---|---|---|---|---|---|---|---|
| 1  | S | S | S | S | Handled | all stores — WAW only, hardware-resolved |  |
| 2  | S | S | S | L | Handled | load is last — no store follows it |  |
| 3  | S | S | L | S | Needs separating | L@2 precedes S@3 (WAR) |  |
| 4  | S | S | L | L | Handled | both loads last — no store follows either |  |
| 5  | S | L | S | S | Needs separating | L@1 precedes S@2, S@3 (WAR) |  |
| 6  | S | L | S | L | Needs separating | L@1 precedes S@2 (WAR) |  |
| 7  | S | L | L | S | Needs separating | L@1, L@2 precede S@3 (WAR) |  |
| 8  | S | L | L | L | Handled | one store first, loads only after |  |
| 9  | L | S | S | S | Needs separating | L@0 precedes S@1, S@2, S@3 (WAR) |  |
| 10 | L | S | S | L | Needs separating | L@0 precedes S@1, S@2 (WAR) |  |
| 11 | L | S | L | S | Needs separating | L@0 precedes S@1; L@2 precedes S@3 (WAR) |  |
| 12 | L | S | L | L | Needs separating | L@0 precedes S@1 (WAR) |  |
| 13 | L | L | S | S | Needs separating | L@0, L@1 precede S@2, S@3 (WAR) |  |
| 14 | L | L | S | L | Needs separating | L@0, L@1 precede S@2 (WAR) |  |
| 15 | L | L | L | S | Needs separating | L@0, L@1, L@2 precede S@3 (WAR) |  |
| 16 | L | L | L | L | Handled | all loads — never conflicts |  |

Context: `LOG.md` 2026-12-20 already verified (via the real RTL, through
the actual MEM/WB pipeline register, not just the bare `quadra_mem.sv`
output wire) that the WAR case is hardware-correct -- the load commits the
pre-bundle value, same posedge, regardless of the later store. The packer
check above hasn't been relaxed to reflect that yet; whether/how to do so
is the open question these 11 rows are really about.
