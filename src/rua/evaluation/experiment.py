from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from rua.backends.mock import Fault
from rua.core.types import HarnessConfig
from rua.evaluation.record import record, revision, run_dir, write_json
from rua.evaluation.runner import run_episode
from rua.tasks import TASKS


class Experiment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    experiment_id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    backend: Literal["mock"]
    task: str
    seeds: list[int] = Field(min_length=1)
    faults: list[str] = Field(min_length=1)
    budgets: dict[str, float | int]
    methods: dict[str, dict]

    @model_validator(mode="after")
    def validate_pairs(self):
        if self.task not in TASKS or set(self.methods) != {"baseline", "harness"}:
            raise ValueError("Unknown task or unmatched methods")
        if set(self.budgets) != {"max_calls", "max_sim_s"}:
            raise ValueError("Both common episode budgets are required")
        if len(set(self.faults)) != len(self.faults) or len(set(self.seeds)) != len(self.seeds):
            raise ValueError("Duplicate seeds or faults")
        for fault in self.faults:
            Fault(fault)
        for name, method in self.methods.items():
            if method.keys() & self.budgets.keys():
                raise ValueError("Cannot override a shared budget")
            self.config(name)
        return self

    def config(self, method: str) -> HarnessConfig:
        return HarnessConfig.model_validate(self.methods[method] | self.budgets)

    @classmethod
    def load(cls, path: Path):
        return cls.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def run_experiment(spec: Experiment, root: Path) -> tuple[Path, dict]:
    folder = run_dir(root, spec.experiment_id)
    rev = revision()
    summary = {}
    write_json(folder / "config.json", spec.model_dump())
    for method in spec.methods:
        config = spec.config(method)
        totals = Counter()
        per_fault = {}
        for fault in spec.faults:
            by_fault = Counter()
            for seed in spec.seeds:
                episode = run_episode(spec.task, seed, Fault(fault), config)
                effective = dict(
                    experiment_id=spec.experiment_id,
                    backend=spec.backend,
                    task=spec.task,
                    seed=seed,
                    fault=fault,
                    method=method,
                    harness=config.model_dump(),
                )
                record(folder / method / fault / str(seed), episode, effective, rev)
                values = asdict(episode.result)
                by_fault.update(
                    episodes=1,
                    **{
                        k: values[k]
                        for k in (
                            "task_success",
                            "false_success_events",
                            "skill_calls",
                            "retries",
                            "replans",
                            "simulation_s",
                        )
                    },
                )
            totals.update(by_fault)
            per_fault[fault] = dict(by_fault)
        summary[method] = {"totals": dict(totals), "faults": per_fault}
    write_json(folder / "summary.json", summary)
    return folder, summary
