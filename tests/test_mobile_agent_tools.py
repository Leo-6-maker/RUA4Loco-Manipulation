"""Host authorization, one-shot execution and the distinction between ACK and evidence."""

import csv
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Event

from rua.agents.mobile_chat import MobileChat
from rua.agents.mobile_demo import EmptySession, NoMotion, demo_tools, prepare_demo, scripted_reply
from rua.agents.mobile_tools import Assignment, MobileTools, Prepared, Settlement, _terminal
from rua.harness.mobile import MobileRequest, TaskResult
from rua.harness.runtime import Runtime

NEAR = MobileRequest("private-assignment")
FAR = MobileRequest("other-assignment", goal_xy=(0.6, 1.0))
GOALS = {"near": NEAR, "far": FAR}


def _args(tools):
    return dict(session=tools.call("rua_capabilities", {})["session"], goal_id="near")


def _granted(prepare):
    return MobileTools(GOALS, prepare, mode="demo", allow_submit=True)


def _verified(request):
    return TaskResult(request.task_id, "verified", "delivery", 4100, True)


class AgentToolsTest(unittest.TestCase):
    def test_read_only_and_session_isolation(self):
        tools = MobileTools(GOALS, prepare_demo, mode="simulation")
        self.assertFalse(tools.call("rua_capabilities", {})["can_submit"])
        self.assertEqual(tools.call("rua_deliver", _args(tools))["reason"], "not_granted")
        other = _granted(prepare_demo)
        self.assertEqual(other.call("rua_deliver", _args(tools))["reason"], "foreign_session")
        other.close()
        self.assertEqual(other.call("rua_deliver", _args(other))["reason"], "not_granted")

    def test_grant_copied_and_catalog_matches(self):
        goals = GOALS.copy()
        tools = MobileTools(goals, prepare_demo, mode="demo", allow_submit=True)
        goals.clear()
        caps = tools.call("rua_capabilities", {})
        self.assertEqual([x["goal_id"] for x in caps["goals"]], ["near", "far"])
        self.assertNotIn(NEAR.task_id, json.dumps(caps))
        for chat, mcp in zip(tools.chat_tools(), tools.mcp_tools(), strict=True):
            self.assertEqual(chat["function"]["name"], mcp["name"])
            self.assertEqual(chat["function"]["parameters"], mcp["inputSchema"])
            self.assertFalse(mcp["inputSchema"]["additionalProperties"])
            self.assertTrue(chat["function"]["strict"])

    def test_no_arbitrary_actions_or_overrides(self):
        tools = _granted(prepare_demo)
        args = _args(tools)
        for override in (
            {"task_id": "mine"},
            {"deadline_s": 99},
            {"goal_xy": [0.6, 1]},
            {"max_retries": 0},
            {"goal_id": "elsewhere"},
            {"goal_id": True},
            {"session": "other"},
            {"result": "verified"},
        ):
            self.assertEqual(tools.call("rua_deliver", args | override)["status"], "error")
        for name in ("robot.submit_skill", "release", "publish", "OP_WALK"):
            self.assertEqual(tools.call(name, args)["status"], "error")
        self.assertEqual(tools.snapshot()["status"], "ready")

    def test_one_launch_under_contention_and_lost_reply(self):
        started = []

        def prepare(assignment):
            started.append(assignment.request)
            raise OSError("do not expose host paths")

        tools = _granted(prepare)
        args = _args(tools)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: tools.call("rua_deliver", args), range(32)))
        self.assertEqual(sum(x.get("duplicate", False) for x in results), 31)
        self.assertEqual(tools.wait(2)["status"], "unknown")
        self.assertEqual(started, [NEAR])
        self.assertNotIn("host paths", json.dumps(results))
        self.assertTrue(tools.call("rua_deliver", args)["duplicate"])
        self.assertEqual(tools.call("rua_deliver", args | {"goal_id": "far"})["status"], "error")
        self.assertEqual(started, [NEAR])

    def test_no_launch_if_host_binds_wrong_goal(self):
        ran = Event()

        def wrong(assignment):
            return Prepared(assignment, prepare_demo(Assignment(FAR)).task, ran.set)

        tools = _granted(wrong)
        tools.call("rua_deliver", _args(tools))
        self.assertEqual(tools.wait(2)["reason"], "binding_mismatch")
        self.assertFalse(ran.is_set())

    def test_identical_request_and_result_cannot_reuse_another_sessions_receipt(self):
        saved = []

        def prepare(assignment):
            task = prepare_demo(assignment).task
            issuer = object()
            task._enrol(issuer)

            def run():
                task.run()
                result = task._publish(issuer, _verified(assignment.request))
                saved.append(Settlement(assignment, result, True, True, True, False))
                return saved[0]

            return Prepared(assignment, task, run)

        first, second = _granted(prepare), _granted(prepare)
        first.call("rua_deliver", _args(first))
        self.assertTrue(first.wait(2)["complete"])
        second.call("rua_deliver", _args(second))
        view = second.wait(2)
        self.assertEqual(saved[0].receipt, saved[1].receipt)
        self.assertNotEqual(saved[0].assignment.attempt_id, saved[1].assignment.attempt_id)
        self.assertEqual(view["status"], "unknown")
        self.assertFalse(view["complete"])
        self.assertNotIn(saved[1].assignment.attempt_id, json.dumps(view))

    def test_cancel_during_preparation(self):
        release, ran = Event(), Event()

        def prepare(assignment):
            release.wait(3)
            return Prepared(assignment, prepare_demo(assignment).task, ran.set)

        tools = _granted(prepare)
        args = _args(tools)
        tools.call("rua_deliver", args)
        pending = tools.call("rua_cancel", {"session": args["session"]})
        self.assertEqual(pending["status"], "cancel_requested")
        release.set()
        self.assertEqual(tools.wait(2)["status"], "cancelled")
        self.assertFalse(ran.is_set())

    def test_inflight_cancel_requests_fence_once_but_eof_is_unknown(self):
        observed, release = Event(), Event()
        fences = []

        class Paused(EmptySession):
            def observe(self):
                observed.set()
                release.wait(3)
                raise EOFError

            def request_fence(self):
                fences.append(1)

        def prepare(assignment):
            task = Runtime.mobile(assignment.request, Paused(), lambda _: NoMotion())
            return Prepared(
                assignment,
                task,
                lambda: Settlement(assignment, task.run(), None, None, None, False),
            )

        tools = _granted(prepare)
        args = _args(tools)
        tools.call("rua_deliver", args)
        self.assertTrue(observed.wait(2))
        self.assertEqual(tools.snapshot()["status"], "running")
        for _ in range(2):
            pending = tools.call("rua_cancel", {"session": args["session"]})
            self.assertTrue(pending["cancel_requested"])
        tools.close()
        release.set()
        self.assertEqual(tools.wait(2)["status"], "unknown")
        self.assertEqual(fences, [1])

    def test_live_verified_waits_for_host_receipt(self):
        published, release = Event(), Event()

        def prepare(assignment):
            task = prepare_demo(assignment).task
            issuer = object()
            task._enrol(issuer)

            def run():
                task.run()
                result = task._publish(issuer, _verified(assignment.request))
                published.set()
                release.wait(3)
                return Settlement(assignment, result, True, True, True, False)

            return Prepared(assignment, task, run)

        tools = _granted(prepare)
        args = _args(tools)
        tools.call("rua_deliver", args)
        self.assertTrue(published.wait(2))
        self.assertEqual(tools.snapshot()["status"], "settling")
        self.assertFalse(tools.snapshot()["complete"])
        release.set()
        self.assertTrue(tools.wait(2)["complete"])
        self.assertFalse(tools.call("rua_cancel", {"session": args["session"]})["cancel_requested"])

    def test_settlement_requires_bound_matching_positive_evidence(self):
        assignment = Assignment(NEAR)
        result = _verified(NEAR)
        good = Settlement(assignment, result, True, True, True, False)
        for evidence in (
            replace(good, assignment=Assignment(NEAR)),
            replace(good, assignment=Assignment(replace(NEAR, goal_xy=FAR.goal_xy))),
            replace(good, receipt=_verified(FAR)),
            replace(good, integrity_fault=True),
            replace(good, full_acceptance=None),
            replace(good, full_acceptance=1),
            replace(good, at42=False),
            None,
        ):
            self.assertEqual(_terminal(assignment, result, evidence)["status"], "unknown")
        for bad in (
            replace(result, claim_tick=4201),
            replace(result, claim_tick=None),
            replace(result, effect_verified=None),
        ):
            self.assertFalse(_terminal(assignment, bad, replace(good, receipt=bad))["complete"])
        partial = _terminal(assignment, result, replace(good, measured_exit42=False))
        self.assertTrue(partial["full_acceptance"])
        self.assertFalse(partial["complete"])

    def test_safety_dominates_and_fault_text_is_private(self):
        assignment = Assignment(NEAR)
        safety = TaskResult(NEAR.task_id, "safety", "private details")
        self.assertEqual(_terminal(assignment, safety, None)["status"], "safety")
        for status in ("failed", "cancelled", "refused", "unknown"):
            result = TaskResult(NEAR.task_id, status, "private details")
            record = Settlement(assignment, result, True, False, False, False)
            view = _terminal(assignment, result, record)
            self.assertTrue(view["at42"])
            self.assertEqual(view["status"], status)
            self.assertNotIn("private", json.dumps(view))
            self.assertFalse(view["complete"])

    def test_chat_model_text_is_untrusted(self):
        tools = demo_tools()
        chat = MobileChat(tools, scripted_reply, "Deliver to b_near.")
        chat.turn()
        self.assertEqual(chat.turn()["result"]["status"], "queued")
        tools.wait(2)
        self.assertEqual(chat.turn()["result"]["status"], "unknown")
        self.assertEqual(chat.history[-1]["tool_call_id"], "demo-2")
        msg = dict(role="assistant", content="Success!")
        chat.complete = lambda **_: dict(choices=[dict(message=msg)])
        self.assertFalse(chat.turn()["task"]["complete"])

    def test_chat_rejects_parallel_duplicate_keys_and_reused_ids(self):
        tools = _granted(prepare_demo)
        args = _args(tools)
        fn = dict(name="rua_deliver", arguments=json.dumps(args))
        call = dict(id="one", type="function", function=fn)
        message = dict(role="assistant", tool_calls=[call, call])
        chat = MobileChat(tools, lambda **_: dict(choices=[dict(message=message)]), "Go")
        with self.assertRaises(ValueError):
            chat.turn()
        message["tool_calls"] = [call]
        fn["arguments"] = '{"goal_id":"far",' + json.dumps(args)[1:]
        with self.assertRaises(ValueError):
            chat.turn()
        fn.update(name="rua_capabilities", arguments="{}")
        chat.turn()
        fn.update(name="rua_deliver", arguments=json.dumps(args))
        with self.assertRaises(ValueError):
            chat.turn()
        self.assertEqual(tools.snapshot()["status"], "ready")

    def test_r42b_projection_against_all_ledger_rows(self):
        """Synthetic optimistic receipts stress the projection. No raw receipts are implied."""
        root = Path(__file__).resolve().parents[1] / "reports/r42b/ledgers"
        rows = []
        for stage in "SCXDL":
            with (root / f"{stage}.csv").open(encoding="utf-8", newline="") as f:
                rows.extend(csv.DictReader(f))
        self.assertEqual(len({r["run_id"] for r in rows}), 251)
        for row in rows:
            req = MobileRequest(row["run_id"])
            result = replace(_verified(req), claim_tick=int(row["done_tick"]))
            assignment = Assignment(req)
            evidence = Settlement(
                assignment,
                result,
                row["at42"] == "1",
                row["measured_exit42"] == "1",
                {"0": False, "1": True, "NA": None}[row["full_acceptance"]],
                row["integrity_fault"] == "1",
            )
            view = _terminal(assignment, result, evidence)
            self.assertEqual(view["complete"], row["J"] == "1", row["run_id"])
            if row["integrity_fault"] == "1":
                self.assertEqual(view["status"], "unknown")
