# Integrated research revisions · R35–R42-B and the language interface

The [integration commit](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/d1da4355e91a5828a57b1eb87c2074259219c366) contains the original
history of all 17 tips below. The pinned tree is `62149c01ea8fc0082a96932015f829fd70d12d49`.
The [CPU check](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52923177821) ran the integrated tests,
the R34 ledger check, headless MuJoCo and E001. The R40 author handoff is
available in its original revision and the [review](../../reports/SYS0_R40_REVIEW.md)
explains why the pooled safety estimate requires caution.

| Former or baseline ref | Immutable tip |
|---|---|
| `engineering/r35b-codex` | [`66535bf893020c097ef88bd358cf08e5e0f4ebc1`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/66535bf893020c097ef88bd358cf08e5e0f4ebc1) |
| `engineering/r36b-codex` | [`d98116924d6a40409aaf771e6c9e65cf9da667de`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/d98116924d6a40409aaf771e6c9e65cf9da667de) |
| `engineering/rua-llm-tools` | [`3579467ad55fc86cab7a136e0906c174939bfc49`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/3579467ad55fc86cab7a136e0906c174939bfc49) |
| `integration/r35-g3-codex` | [`f4f7237a238a7fd54d9a99a630b29cca3beb33fe`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/f4f7237a238a7fd54d9a99a630b29cca3beb33fe) |
| `integration/r36-joint` | [`2c96a32a1418bb014a66586560719bb211b25f24`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/2c96a32a1418bb014a66586560719bb211b25f24) |
| `main` | [`eae054e181a7dddbe18301a47ac6d6e751fe6e5d`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/eae054e181a7dddbe18301a47ac6d6e751fe6e5d) |
| `research/r35a-agy` | [`18a96c3b30bb6414b680cab144f81f42b4324f35`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/18a96c3b30bb6414b680cab144f81f42b4324f35) |
| `research/r36a-agy` | [`a614740bacc8ec641f329bbf538db3e7d5f4ccd5`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/a614740bacc8ec641f329bbf538db3e7d5f4ccd5) |
| `research/r37-progress-codex` | [`9f1532b6b86e9fe0854a58782d9107fa1ab83f2b`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/9f1532b6b86e9fe0854a58782d9107fa1ab83f2b) |
| `research/r38-effects-codex` | [`ce5e9ee3b8ccea31464380e492986865fbaae7d4`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/ce5e9ee3b8ccea31464380e492986865fbaae7d4) |
| `research/r39-overlap-codex` | [`bbeffdefffb93abc5ad9198b2e4c23d9a751e219`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/bbeffdefffb93abc5ad9198b2e4c23d9a751e219) |
| `research/r40-agy` | [`e038d25bbe85c941774b815d5f92ee5de6204d91`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/e038d25bbe85c941774b815d5f92ee5de6204d91) |
| `research/r41a-agy` | [`7f14da3e0bc0ec404c254e4b5d702d118ce0406a`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/7f14da3e0bc0ec404c254e4b5d702d118ce0406a) |
| `research/r41b-agy` | [`b3161412738fdc558521d33337737075d021af8e`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/b3161412738fdc558521d33337737075d021af8e) |
| `research/r42a-agy` | [`22b98d330314367ff8c58ef847650a6026acd52f`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/22b98d330314367ff8c58ef847650a6026acd52f) |
| `research/r42b-agy` | [`eb25847087f2aab0605122f2fde1594cc2ae4601`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/eb25847087f2aab0605122f2fde1594cc2ae4601) |
| `review/r37-g4-codex` | [`ba4b4d7e6c6867e8d3558e132ee2e0ba40627b51`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/ba4b4d7e6c6867e8d3558e132ee2e0ba40627b51) |

## Recovery and branch policy

Use the SHA above for an old report or script. With complete history, verify
`git merge-base --is-ancestor <sha> origin/main` before retiring a branch.
Check its remote head again and exclude active work or any open PR.
Recover a revision locally with `git worktree add --detach ../rua-review <sha>`.
Keep the original worktrees, raw data, manifests and STOP records.
Historical launch instructions and branch names in frozen sources are archival.

The live R43 branch appeared during integration and is outside this snapshot.
The [current assignment](../../NEXT.md) owns its schedule. No git operation
here resumes a campaign or validates the recorded physical trajectories.
