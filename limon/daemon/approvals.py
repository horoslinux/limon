"""Actions awaiting approval. There is no interactive terminal: tasks go into a persistent queue
and the user approves them from another terminal with `limon approve <id>`. The approval is bound
to the action's fingerprint (digest); if the record is changed, it is not executed."""

import json
import time
from typing import Callable, List

from .. import constant
from .actions import Action, ActionError, parse_action
from .store import Store


class ApprovalError(Exception):
    pass


class Approvals:
    def __init__(self, store: Store, ttl: int, clock: Callable[[], float] = time.time):
        self.store, self.ttl, self.clock = store, ttl, clock

    def create(self, event_id: int, action: Action, risk: int, reasons: str) -> str:
        return self.store.add_task(
            event_id, action.to_dict(), action.digest(), risk, reasons, "pending", self.ttl, self.clock()
        )

    def pending(self) -> List[dict]:
        self.store.expire_tasks(self.clock())
        return self.store.list_tasks(["pending"])

    def approve(self, task_id: str) -> dict:
        self.store.expire_tasks(self.clock())
        t = self.store.get_task(task_id)
        if not t:
            raise ApprovalError(constant.TASK_NOT_FOUND.format(task_id))
        if t["status"] != "pending":
            raise ApprovalError(constant.TASK_NOT_PENDING.format(t['status']))
        try:
            if parse_action(json.loads(t["action"])).digest() != t["digest"]:
                raise ApprovalError(constant.TASK_TAMPERED)
        except (ActionError, ValueError):
            raise ApprovalError(constant.TASK_ACTION_INVALID)
        if not self.store.transition_task(task_id, "pending", "approved", self.clock()):
            raise ApprovalError(constant.TASK_ALREADY_HANDLED)
        return self.store.get_task(task_id)

    def reject(self, task_id: str) -> dict:
        t = self.store.get_task(task_id)
        if not t:
            raise ApprovalError(constant.TASK_NOT_FOUND.format(task_id))
        if not self.store.transition_task(task_id, "pending", "rejected", self.clock()):
            raise ApprovalError(constant.TASK_NOT_PENDING.format(t['status']))
        return self.store.get_task(task_id)

    def approved(self) -> List[dict]:
        return self.store.list_tasks(["approved"])
