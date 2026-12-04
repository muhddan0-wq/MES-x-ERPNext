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
