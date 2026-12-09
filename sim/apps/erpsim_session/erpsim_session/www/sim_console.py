"""The simulator console (Phase 8): http://sim.localhost:8010/sim-console on the disposable sim site only.

A test tool for the OEE work, not part of the MES: it lives in the erpsim_session app, so it exists only where
the simulator is installed and is never deployed with the MES. Sign in to the sim site first (System Manager or
Simulation Manager); the page then calls erpsim_session.api.* with that browser session.
"""
import frappe

from erpsim_session import session as svc

no_cache = 1


def get_context(context):
    if frappe.session.user == "Guest":
        frappe.local.flags.redirect_location = "/login?redirect-to=/sim-console"
        raise frappe.Redirect
    svc.authorize()              # simulation site + System Manager / Simulation Manager, else refused
    context.no_cache = 1
    context.csrf_token = frappe.sessions.get_csrf_token()
    context.sim_user = frappe.session.user
    return context
