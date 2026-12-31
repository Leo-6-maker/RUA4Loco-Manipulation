# SYS0-R35-A3 Critical-Budget (~11.7 s) Counterfactual Closeout Report

**Grant ID**: `r35-a3-t1-03-05-v1` · **Approval SHA-256**: `b513785bd7af2ea9e286e698cacea89175092e896ac30d1b5e70219dfc2760b9`  
**Execution SHA**: `16bd249fe1731d9f055b414cc6d33dd229ad19da` · **Origin Main SHA**: `1062d79f5798dec73450c3deec13bd92ff2090ca`  
**Executed**: `8/8` · **Reruns**: **`0`** · **Safety Stops**: `0` · **Stop Reason**: `completed_all_8_cells`  
**Homology (`[0, fork_k)` + 52d/12d + 11 blocks)**: `True` · **Natural Parity (`orig_H1 == ARM`, 2/2)**: `True`

---

## 1. Primary Endpoint (42 s Physical Delivery) & Credible Claim Summary (2 In-Domain `T1_in` States)

- **ARM (natural H1 choice)**: **`2/2`** 42 s physical delivery · **`1/2`** credible claim by 42 s
- **BASE (forced single intervention)**: **`2/2`** 42 s physical delivery · **`0/2`** credible claim by 42 s
- *Scope caveat*: Only 2 strong-disturbance (`-0.186 N·s`) in-domain `T1_in` states (`T1S2_03` at `11.72 s`, `T1S2_05` at `11.78 s`, 6 distinct state-action pairs; `orig_H1` and `ARM` are natural duplicates). No out-of-domain or `< 10.8 s` states; does not estimate universal success or premature-refusal rates.

---

## 2. All 8 Cold-Start Cells (Strict Execution Order)

| Order | Run | `t_rem` | `phys42` | `cred42` | `close` | `lift` | `open` | `place100` | `exit_RET` | `claim` | `low100` | Final Phase | 42 s `(p, s, xy_mm)` |
|---:|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| `1` | `A3_T1S2_03_orig_H1` | `11.72` | `True` | `True` | `3.530` | `4.888` | `8.900` | `9.306` | `11.060` | `11.410` | `11.380` | `DONE` | `(0, 4, 3.160)` |
| `2` | `A3_T1S2_03_ARM` | `11.72` | `True` | `True` | `3.530` | `4.888` | `8.900` | `9.306` | `11.060` | `11.410` | `11.380` | `DONE` | `(0, 4, 3.160)` |
| `3` | `A3_T1S2_03_BASE` | `11.72` | `True` | `False` | `4.210` | `5.564` | `9.580` | `10.000` | `—` | `—` | `12.030` | `RETRACT` | `(0, 4, 1.481)` |
| `4` | `A3_T1S2_03_HOLD` | `11.72` | `False` | `False` | `—` | `—` | `—` | `—` | `—` | `—` | `—` | `ABORTED` | `(0, 4, 63.567)` |
| `5` | `A3_T1S2_05_orig_H1` | `11.78` | `True` | `False` | `4.210` | `5.574` | `9.790` | `10.174` | `—` | `—` | `12.268` | `RETRACT` | `(0, 4, 3.494)` |
| `6` | `A3_T1S2_05_ARM` | `11.78` | `True` | `False` | `4.210` | `5.574` | `9.790` | `10.174` | `—` | `—` | `12.268` | `RETRACT` | `(0, 4, 3.494)` |
| `7` | `A3_T1S2_05_BASE` | `11.78` | `True` | `False` | `4.980` | `6.332` | `10.410` | `10.838` | `—` | `—` | `—` | `RETRACT` | `(0, 4, 5.225)` |
| `8` | `A3_T1S2_05_HOLD` | `11.78` | `False` | `False` | `—` | `—` | `—` | `—` | `—` | `—` | `—` | `ABORTED` | `(0, 4, 74.699)` |

---

## 3. Ledgers & Verification

- Ledgers: [`episodes_a3.csv`](episodes_a3.csv), [`paired_2state_summary.csv`](paired_2state_summary.csv), [`homology_and_parity_a3.csv`](homology_and_parity_a3.csv), [`events_a3.jsonl`](events_a3.jsonl), [`a3_manifest.json`](a3_manifest.json).
- First Failure / Stop Detail: `none`.
- Pure-stdlib verification: `python3 -I -B research/r35a/a3/verify_a3.py --require-results`.
