import secrets

import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime

from erpsim_session import state_machine as sm
from erpsim_session.guard import assert_simulation_site, environment_key


class SimulationSession(Document):
    def autoname(self):
        # Unique across resets too: the naming series is restored with the baseline, a timestamp+random is not.
        self.name = f"SIM-{now_datetime():%Y%m%d-%H%M%S}-{secrets.token_hex(3).upper()}"

    def before_insert(self):
        assert_simulation_site()
        self.environment = environment_key()
        if self.status not in (None, "", sm.IDLE):
            frappe.throw("A simulation session is always created in IDLE; use the API to start it.")
        self.status = sm.IDLE
        self.generated_event_count = 0

    def validate(self):
        assert_simulation_site()
        sm.check_state(self.status)
        if not self.is_new() and not self.flags.via_transition:
            before = self.get_doc_before_save()
            if before and (before.status != self.status or (before.active_lock or None) != (self.active_lock or None)):
                frappe.throw("Session status can only change through the erpsim_session.api methods "
                             "(start / pause / resume / stop / reset).")
            if before and before.status != sm.IDLE and self._selection_changed(before):
                frappe.throw("Workstations and Work Orders are fixed once a session has left IDLE.")
        try:
            self.time_speed = sm.validate_speed(self.time_speed)
        except ValueError as e:
            frappe.throw(str(e))
        # The lock column is derived from the status, never set by hand.
        self.active_lock = sm.lock_value(self.status, self.environment or environment_key())

    def on_trash(self):
        if sm.holds_lock(self.status):
            frappe.throw(f"Session {self.name} is {self.status}; stop it before deleting it.")

    def _selection_changed(self, before) -> bool:
        key = lambda d: ([r.workstation for r in d.workstations], [r.work_order for r in d.work_orders])
        return key(before) != key(self)
