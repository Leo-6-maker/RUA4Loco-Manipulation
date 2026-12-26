# SYS0-R35-A G3 v2.1 Four-File Compatible Bundle

- **Bundle Directory (exactly 4 files)**: `reports/r35a/g3_v2_1/` (`contract.json`, `inputs.json`, `judge.json`, `trace_hashes.csv`)
- **Preserved Prior Bundle**: `reports/r35a/g3_v2/` (untouched)
- **Parent Provenance & SHA-256 Manifest**: [`reports/r35a/g3_v2_1_manifest.json`](g3_v2_1_manifest.json)
- **Exporter**: [`research/r35a/build_g3_v2_1.py`](../../research/r35a/build_g3_v2_1.py)
- **Offline Zero-Dependency Verifier**:
  ```bash
  python3 -I -B research/r35a/verify_g3_v2_1.py
  ```

## Four-File Raw SHA-256 Digests (LF, UTF-8)

| File | Bytes | SHA-256 |
|---|---:|---|
| `g3_v2_1/contract.json` | 2351 | `8085724a88500d2908b9338bbc2270d22182948678a2b2d961a7d6f2bd76bbf4` |
| `g3_v2_1/inputs.json` | 1407 | `3b4d47e35aea7a30bcb9962b0888ee42bda8500cf5eef259d61c92b0499a18a1` |
| `g3_v2_1/judge.json` | 76340 | `c4743417a23b9c284a8bf64524b88ec448ea160c6117726bfb9846f29ca4c8bf` |
| `g3_v2_1/trace_hashes.csv` | 375 | `7b4d5fd81759cd146fe1d2b23a560dfab99805bd1644a05268dce9c3f4054a53` |

## Source Provenance & R34 vs. A G2 Slice Parity

All three half-open little-endian `<f8` slices were computed directly from the original host R34 `testbed34` archive (`confirm34_oracle/C34_F7_late_time_infeasible_b_s0_H1`) and independently cross-checked against A's G2 `orig_H1` archive (`R35A_C34_F7_late_time_infeasible_b_s0_orig_H1`):

| Slice | Stream | Steps `[start, end)` | Columns | Rows | R34 Archive SHA-256 | Match A G2 `orig_H1` |
|---|---|---|---:|---:|---|:---:|
| `states_pre` | `states` | `[5750, 21435)` | `0:63` | `15685` | `5ee9bcc67224360f0f86455bad3a031614bff3c27456f06fd19cf3a9b3032de3` | `True` |
| `states_hold` | `states` | `[21435, 21555)` | `0:63` | `120` | `3dfbab471b8598e33f5265c8537aba770c3d1bedadd4dcc68f1fe61a34fe6f0a` | `True` |
| `ticks_pre` | `ticks` | `[5750, 21435)` | `0:3+4:24` | `6274` | `667132faa2e76886172b8820946dc40d3970653c18732331f34fb9252c420fb6` | `True` |
