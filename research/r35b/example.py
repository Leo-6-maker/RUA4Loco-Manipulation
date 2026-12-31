"""The user-facing agent needs only an assigned session and a read-only provider."""

from rua.harness.mobile import MobileRequest
from rua.harness.runtime import Runtime


def deliver(task_id, session, policy_provider, *, cancel_when=None):
    task = Runtime.mobile(MobileRequest(task_id), session, policy_provider)
    task.run(cancel_when=cancel_when)
    # The supervisor reconciles post-run evidence. Until then EOF is unknown.
    return task
