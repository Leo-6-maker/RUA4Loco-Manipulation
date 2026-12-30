# R41-B Protocol: Safe-Retract-Before-Release (`WG v2`) + Full A / F / C / Q Execution

- **User autonomous authorization UTC**: `2026-12-30T05:17:46Z` (`2026-12-30T14:17:46+09:00`, explicit principal-investigator instruction to proceed autonomously without clearing R41-A's sealed STOP)
- **Parent commit**: `7f14da3e0bc0ec404c254e4b5d702d118ce0406a` (`research/r41a-agy`, R41-A STOP intact & unmodified)
- **Locked allocation matrix**: `research/r41b/blocks.csv` (verbatim byte copy, `SHA-256: d253f151f85333140d351b4ef6eb2064f560e76604a1c757f171eb250e945eec`)
- **Frozen native testbed**: `tail.PLANT` (`SHA-256: 56174811836ce7f95e439f939f397eb23386672a3a2cde29ec0566046bd52bc7`, 100% unchanged)

## 1. Shared Safety Upgrade (`WG v2`, Identical Across Control `B` & Candidate `V`)

Directly resolves the two physical boundaries discovered in R40 + R41-A without altering frozen controllers, skills, or protections:
1. **`SAFE_RETRACT_ABORT` (fixes R41A_A03 post-`OP_RELEASE` gravity-sag collision)**: When `WG` aborts a high-windup non-graspable descent, NEVER emit bare `OP_RELEASE` at low clearance. First execute active `mode=2` upward lift (`dz = +0.085 m`, `dur = 0.78 s`, up to 2 steps) until deployable wrist clearance `>= 70 mm`, then issue `OP_RELEASE`.
2. **Critical-windup / low-wrist boundary (fixes R40A1_06 `0.311 mm` & R40H2_18 `2.30 mm`)**: Trigger when `windup_debt >= 84 mm`, `projected_debt >= 98 mm`, `wrist_clear <= 28 mm`, and (`last_progress <= 2.5 mm` OR `wrist_clear <= 19 mm`), leaving all safe `>= 5.3 mm` descents (`projected <= 94.7 mm`) untouched.

## 2. Stages & Strict Separation

| Stage | Role | Blocks × Arms | Cells | Prior Execution |
|---|---|---|---:|---|
| `S0` | DEV falsification proof (`R41A_A03`, `R40A1_06`) | 2 × 1 | 2 | Re-test of R41-A STOP & R40 near-miss (DEV only) |
| `A` | Async variance (`V_A` vs `V_B`, identical policy) | 4 × 2 | 8 | Same 4 blocks under `WG v2` |
| `F` | 2×2 orthogonal decomposition (`W` × `T`) | 16 × 4 | 64 | **0 prior cells** (100% fresh untouched) |
| `C` | **SOLE PRIMARY CONFIRMATORY COMPARISON** (`V` vs `B`) | 64 × 2 | 128 | **0 prior cells** (100% fresh untouched) |
| `Q` | Post-C single-variable mechanism discovery (`Q` vs `V`) | 8 × 2 | 16 | **0 prior cells** (DEV, frozen separately after C) |

Strict hard-stop semantics remain 100% active: any native safety protection or integrity fault writes `STOP.json` and halts all new physical starts immediately.
