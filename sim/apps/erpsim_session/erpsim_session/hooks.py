app_name = "erpsim_session"
app_title = "ERPSim Session"
app_publisher = "MES-x-ERPNext simulator"
app_description = "Simulation session manager for the disposable erpsim site. Never install on a live site."
app_email = "simulator@local.test"
app_license = "MIT"
required_apps = ["frappe", "erpnext"]

# Both refuse unless the site is the erpsim simulation site (see erpsim_session/guard.py).
before_install = "erpsim_session.install.before_install"
after_install = "erpsim_session.install.after_install"

# F0 (2026-12-08): mes_oee's OEE window follows the simulated clock. mes_oee reads the real clock unless a site
# registers this hook, so production code no longer knows about the simulator (MES-SYSTEM-DOCUMENTATION 9.7).
mes_oee_clock = "erpsim_session.clock.sim_now"
