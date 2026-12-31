# Independent J1 prefix audit

I found **three original proposals with an alternate choice** on five sealed H1/R1 schedules. C3-A differs from both C0 and C1 on P05, and from C2 on P03. These observations establish reachability. They leave the safety, completion and delivery of the changed branches unknown.

| Original order | Placement | Tick | C0 move ID | C1 | C2 | C3-A | Original write / receive / visible ticks |
|---|---|---|---|---|---|---|---|
| 13 | 1 | 2261 | 1133 | move | wait | move | 2262 / 2263 / 2264 |
| 22 | 2 | 3487 | 1104 | move | wait | wait | 3488 / 3489 / 3490 |
| 22 | 2 | 3581 | 1106 | enter RELEASE | outside prefix | outside prefix | 3582 / 3583 / 3584 |

C2 and C3-A leave the observed P05 prefix together. Only P03 distinguishes them. At 1133 the last progress was 0.846 mm and the lower margin was +8.872 mm. At 1104 the corresponding numbers were −0.468 mm and −31.758 mm. One move earlier, 1103 had a negative margin of −5.993 mm but a wrist lower estimate of 28.388 mm. The sum was still above 20 mm. Orders 1, 10 and 19 showed no departures.

## Method

I derived initial choices from CANDIDATES.md, the frozen R34 definitions and original feeds in a clean export of `863d4b1268dfdc04f382753850d4588e3fe3be56` before opening the authors’ screen. The program imports no RUA modules. It checks 52 consumed raw files against the pinned 1,362-entry index, including the J1 batch seal. It expands 128 unique stage-local run IDs from the two published matrices, checks balance and J1 exclusions, and reads only static D/V metadata.

The independent interpreter replays the observed H1 branches from startup. It regenerates 20,817 noisy frames with 1,106 dropped deliveries, including skipped decision ticks. It reproduces all 19,686 selected packets byte for byte, including 19,446 H1 proposals. R1 reconstruction finds 554 sends and 6 withdrawals. On order 10, IDs 1088 and 1091 were vetoed with their predecessors still unconfirmed at proposal time. Neither veto advances the placement count. The original 33 dispatched placement moves have matching logged receiver events, drive clocks and six-joint PD efforts. Those post-hoc checks never enter a decision.

Each alternate stops at the first different packet. Comparison reads the frozen tables only after independent reconstruction. All 20 prefixes and 159 placement witnesses agree. The maximum absolute discrepancy across 1,502 numeric checks is below 1.5e−13 mm. The ordered prefix digests include archived FSM state hashes as opaque data. This implementation reconstructs behavior independently and leaves the original internal serialization unchecked.

## Boundary review

The adapter receives current goal, posture, TCP and projected vision. Raw contact fields 36 and 37 are replaced with proxies. The causal binder checks packet time against the prior send. The chooser sees zeroed packet time and event flags. Static index inspection complements the replay. It does not establish non-interference for arbitrary future code.

Order 22 contains a distinct protection packet after ordinary tick 3776. Its 500 Hz event is at absolute step 24728, relative step 18883, epoch 2 and active ID 1110. The last state is step 24727. There is no later write or bound legacy EOF time. No missing receipt or settlement was reconstructed.

I also inspected the R37 adapter and protected-terminal path at `db31ae6a254b21eba441074fe5697b2f3663c47f`. It preserves the wait allowance across intent changes within a placement and checks alarm identity, epoch, active ID, export order, event and state coverage. The revision permits C1’s empty phase transition without an extra stance check. All 44 observed decision points were standing. The 20-prefix comparison is unchanged. This static review and the historical replay cannot qualify post-wait control, live SDK behavior, acknowledgement handling, restart or any launch.

## Reproduction

From a clean project root with RAW pointing to the sealed J1 directory, run the following commands. Both programs write JSON to stdout. Omit `--compare` for the standalone estimates. Add `--details` for every placement witness.

```sh
OPENBLAS_NUM_THREADS=1 .venv/bin/python -I -B research/r37/review/prefix_audit.py --compare
OPENBLAS_NUM_THREADS=1 .venv/bin/python -I -B research/r37/review/prefix_challenges.py
```

The second command tests only the independent auditor. It rejects 15 in-memory mutations, including a rehashed counterfactual suffix, invented success, false active ID and post-alarm write. Replacing both raw contact fields leaves all 3,777 ordinary frames of order 22 unchanged. A 1 mm X perturbation at tick 10 first changes the projected data at tick 13.
