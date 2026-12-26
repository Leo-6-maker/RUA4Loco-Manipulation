"""Published B review probes, converted to ordinary failing-first assertions."""

import json
from dataclasses import asdict
from types import SimpleNamespace as NS

import pytest

from research.r35b import settle
from research.r35b.b2 import audit
from research.r35b.b2.provider import provider
from rua.harness.mobile import MobileRequest, MobileTask, primitive

from .test_b1_boundary import EarlyClaim, OneFrame


class Claim(EarlyClaim):
    def step(self, row):
        self.tick = int(row[0])
        return super().step(row)

    def summary(self):
        return dict(
            claimed_success=self.claim, done_tick=self.tick if self.claim else -1, aborted=False
        )


def test_effective_decision():
    req = MobileRequest("fixture")
    p = provider(req)
    assert settle.policy_digest(p, req) == settle.POLICY
    p.decision = "B"
    with pytest.raises(ValueError):
        settle.policy_digest(p, req)


@pytest.mark.parametrize("k,expected", [(4199, 4199), (4200, 4200), (4201, None)])
def test_exact_terminal_frame(k, expected):
    class Feed(OneFrame):
        def bind(self, name):
            super().bind(name)
            r = list(self.buffer[0])
            r[0] = k
            r[1] = r[2] = k * 0.01
            self.buffer = [tuple(r)]

    t = MobileTask(MobileRequest("fixture"), Feed(), Claim)
    result = t.run()
    assert result.claim_tick == expected and not result.verified


def test_exit_and_io_one_truth(tmp_path, monkeypatch):
    class Broken(OneFrame):
        def observe(self):
            raise OSError

    s = Broken()
    s.folder, s.rows, s.host, s.checks, s.withdrawn = tmp_path, [], None, {}, {}
    req = MobileRequest(tmp_path.name)
    task = MobileTask(req, s, Claim)
    proc = NS(poll=lambda: 1, returncode=1)
    monkeypatch.setattr(settle, "binding", lambda *_: dict(task_id=req.task_id))
    control = settle.SupervisedRun(task, proc)
    task.run()
    result = control.finish()
    final = json.loads((tmp_path / "settlement.json").read_bytes())
    assert (
        (result.status, result.reason)
        == (final["status"], final["reason"])
        == ("failed", "plant_exit")
    )
    assert control.finish() is task.reconcile() is result


def test_top_task_id_even_after_resealing(tmp_path, monkeypatch):
    name = tmp_path.name
    req = MobileRequest(name)
    binding = dict(
        task_id=name,
        run_id=name,
        origin_step=5750,
        goal_sha256="x",
        session_id="s",
        request_sha256=audit.canonical(asdict(req)),
        transport="direct",
        async_rt=False,
        delay_ms=0,
        protocol="B1.3-v1/R34",
        policy="H1+G1",
        plant_sha256=settle.PLANT,
        judge_sha256="h",
        policy_sha256="h",
        common_sha256="h",
        owner="direct",
        transport_id="s",
    )
    task = dict(
        task_id=name, status="verified", reason="delivery", claim_tick=2000, effect_verified=True
    )
    src = dict.fromkeys(
        ["states.bin", "ticks.bin", "events.csv", "markers.csv", "binding.json", "feed"], "h"
    )
    src["decisions"] = audit.canonical([])
    final = dict(binding=binding, exit_code=0, sources=src, receipt_digest="r", **task)
    data = dict(task=task, xr=None)
    monkeypatch.setattr(audit, "digest", lambda *_: "h")
    monkeypatch.setattr(audit, "synchronous_gate", lambda *_: None)
    monkeypatch.setattr(audit, "receipt_hash", lambda *_: "r")
    monkeypatch.setattr(audit.judge, "_read_csv", lambda *_: [])
    monkeypatch.setattr(audit.judge, "_rows", lambda *_: [])
    (tmp_path / "binding.json").write_text(json.dumps(binding))

    def read():
        (tmp_path / "settlement.json").write_text(json.dumps(final))
        files = {f: settle.checksum(tmp_path / f) for f in ("binding.json", "settlement.json")}
        (tmp_path / "hashes.json").write_text(json.dumps(files))
        assert files["settlement.json"] == settle.checksum(tmp_path / "settlement.json")
        return audit.public_binding(
            tmp_path, data, dict(goal_sha256="x"), dict(run_id=name, transport="direct")
        )

    assert read() == "s"
    final.update(task_id="foreign")
    with pytest.raises(ValueError, match="bad settlement"):
        read()


@pytest.mark.parametrize("kind", ["counter", "action"])
def test_terminal_transaction_isolation(kind):
    class P(Claim):
        cid = 1000

        def step(self, r):
            p = super().step(r)
            self.cid += 1
            return primitive(3, self.cid, 1) if kind == "action" else p

    class Feed(OneFrame):
        def bind(self, name):
            super().bind(name)
            r = list(self.buffer[0])
            r[0] = 4200
            self.buffer = [tuple(r)]

    task = MobileTask(MobileRequest("deadline"), Feed(), P)
    assert task.run().claim_tick is None and task.policy.cid == 1000
