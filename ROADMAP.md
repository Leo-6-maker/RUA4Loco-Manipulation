# Research roadmap

| Phase | Status | Exit evidence |
| --- | --- | --- |
| P0 · Project foundations | Complete | Reproducible Python environment, source audit, tests and CI definition |
| P1 · Execution harness | Complete for E0 | Four scripted tasks, eight skills, bounded faults and paired E001 replay |
| P2A · Headless physics | Complete | Falling box settles and passes independent contact checks |
| **P2B · E002 reach** | **Next** | A planar base and simple arm reach world targets under deterministic reset and explicit simulation budgets |
| P3 · Dynamic pick and recovery | Planned | Measure contact, lift, slip and release with a physics-based scorer |
| P4 · Go2 + ARX5 | Planned | Authorize dependencies, validate transport and clocks, then test one bounded reference with native safeguards |
| P5 · Agent and perception | Planned | Compare scripted and learned planning under a fixed execution contract |
| P6 · Matched studies | Planned | Predeclare splits, perturbations, ablations and reporting rules |

## Next decision

E002 should validate observation frames and reset repeatability before adding a gripper.
Keep E001 fixed. Use a separately named configuration and metric for each physics experiment.
Real hardware requires a separate review of platform limits and operating conditions.
