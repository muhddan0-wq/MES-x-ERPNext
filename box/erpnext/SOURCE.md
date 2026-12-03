# Where `server_scripts/` comes from

Copied from `msf4-0/erpnext-v16-integrations-demo` (the erpnext-copilot repository), folder
`mes/server_scripts/`, at commit `41e6c6da1d913fe24c11e0c3a68c7490deb3960b` (2026-12-02).

One local change: in `_prelude.py`, `API_USERS` and `EMPLOYEE_COMPANIES` read
`M.get(...)` with the old values as defaults. That lets `box/setup/mesbox.py` fill them in for each
site. The original bench installer still gets the old values.

`box/setup/mes_schema.py` is a copy of the DocType and custom-field definitions in that repository's
`mes/setup/install_shopfloor.py`.

To update: copy the newer `mes_*.py` and `_prelude.py` here, re-apply the `M.get` change, update this
commit, and run `docker compose up -d --build setup`. Setup sees that the build changed, updates the
scripts on ERPNext, and re-imports the app.
