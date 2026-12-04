import frappe
from frappe.model.document import Document

from erpsim_session import workflow_rules as wr
from erpsim_session.guard import assert_simulation_site


class SimulationWorkflowEvent(Document):
    def autoname(self):
        # Session IDs are unique across resets, and seq is unique within a session (DB index below).
        self.name = f"{self.session}-W{int(self.seq):05d}"

    def validate(self):
        assert_simulation_site()
        if not self.flags.via_workflow_engine:
            frappe.throw("Workflow events are written only by the erpsim_session workflow engine "
                         "(erpsim_session.api.workflow_step).")
        if not self.is_new():
            frappe.throw("Workflow events are immutable.")
        if self.step not in wr.STEPS:
            frappe.throw(f"Unknown workflow step {self.step!r}.")

    def on_trash(self):
        frappe.throw("Workflow events are not deleted one by one; a simulation reset wipes them.")


def on_doctype_update():
    frappe.db.add_unique("Simulation Workflow Event", ["session", "seq"], constraint_name="session_seq")
    frappe.db.add_index("Simulation Workflow Event", ["session", "work_order", "seq"], index_name="session_wo_seq")
