app_name = "mes_oee"
app_title = "MES OEE"
app_publisher = "SHRDC"
app_description = "OEE engine for the MES: per-workstation and plant A/P/Q/OEE from Job Cards, Workstations and Downtime Entries"
app_email = "mes@example.com"
app_license = "MIT"
required_apps = ["erpnext"]

# Creates/updates the API Server Script `mes_oee_dashboard`, the bridge the AppSmith widgets use
# (they may only call /api/method/mes_[a-z_]+). See mes_oee/install.py.
after_install = "mes_oee.install.after_install"
after_migrate = "mes_oee.install.after_migrate"
