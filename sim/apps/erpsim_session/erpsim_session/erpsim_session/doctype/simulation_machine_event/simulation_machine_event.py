import frappe
from frappe.model.document import Document

from erpsim_session import machine_state as ms
from erpsim_session.guard import assert_simulation_site


class SimulationMachineEvent(Document):
    def autoname(self):
        # Session IDs are unique across resets, and seq is unique within a session (DB index below).
        self.name = f"{self.session}-E{int(self.seq):05d}"

    def validate(self):
        assert_simulation_site()
        if not self.flags.via_machine_engine:
            frappe.throw("Machine events are written only by the erpsim_session machine engine "
                         "(erpsim_session.api.machine_transition).")
        if not self.is_new():
            frappe.throw("Machine events are immutable.")
        ms.check_state(self.from_state)
        ms.check_state(self.to_state)

    def on_trash(self):
        frappe.throw("Machine events are not deleted one by one; a simulation reset wipes them.")


def on_doctype_update():
    # A second writer that somehow skipped the session row lock still cannot reuse a sequence number.
    frappe.db.add_unique("Simulation Machine Event", ["session", "seq"], constraint_name="session_seq")
    frappe.db.add_index("Simulation Machine Event", ["session", "workstation", "seq"], index_name="session_ws_seq")
