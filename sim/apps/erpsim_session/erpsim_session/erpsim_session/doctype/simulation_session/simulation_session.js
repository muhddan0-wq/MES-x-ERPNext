// Simulation Session form: live machine states (Phase 4) and manufacturing workflow (Phase 5), erpsim_session. Read-only; changes go through the API.
const ERPSIM_MACHINE_COLOURS = {
	RUNNING: "green", IDLE: "gray", DOWN: "red", REPAIRING: "orange", SETUP: "blue",
	STARVED: "yellow", BLOCKED: "purple", QUALITY_HOLD: "pink", OFFLINE: "darkgrey",
};

frappe.ui.form.on("Simulation Session", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Machine Events"), () =>
			frappe.set_route("List", "Simulation Machine Event", { session: frm.doc.name }));
		frm.add_custom_button(__("Workflow Events"), () =>
			frappe.set_route("List", "Simulation Workflow Event", { session: frm.doc.name }));
		erpsim_render_machines(frm);
	},
});

function erpsim_render_machines(frm) {
	const field = frm.get_field("machine_states_html");
	if (!field) return;
	const $w = field.$wrapper;
	if (!frm.doc.started_at) {
		$w.html(`<p class="text-muted">${__("Every selected workstation starts IDLE when the session starts.")}</p>`);
		return;
	}
	frappe.call({ method: "erpsim_session.api.machine_states", args: { session: frm.doc.name } }).then((r) => {
		const d = r.message || {};
		const esc = frappe.utils.escape_html;
		const fmt = (s) => {
			s = Math.round(s || 0);
			const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
			return h ? `${h}h ${m}m` : `${m}m ${s % 60}s`;
		};
		const rows = (d.machines || []).map((m) => `
			<tr>
				<td>${esc(m.workstation)}</td>
				<td><span class="indicator-pill ${ERPSIM_MACHINE_COLOURS[m.machine_state] || "gray"}">${esc(m.machine_state)}</span></td>
				<td>${esc(m.cause_label || m.cause || "")}</td>
				<td>${esc(m.since_sim_time || "")}</td>
				<td>${fmt(m.seconds_in_state)}</td>
				<td>${esc(m.oee_state || "")}</td>
				<td>${m.mes_machine_issue ? `<a href="/app/mes-machine-issue/${encodeURIComponent(m.mes_machine_issue)}">${esc(m.mes_machine_issue)}</a>` : ""}</td>
				<td class="text-muted small">${esc(Object.keys(m.allowed_next || {}).join(", "))}</td>
			</tr>`).join("");
		const note = d.accepting_events
			? __("Accepting machine events (session RUNNING).")
			: __("Not accepting machine events: the session is {0}.", [esc(d.status || "")]);
		$w.html(`
			<p class="text-muted small">${note} ${__("Simulation time")}: ${esc(String(d.simulation_time || ""))}.
				${__("Machine events")}: ${d.machine_event_count || 0}.</p>
			<table class="table table-bordered table-sm">
				<thead><tr><th>${__("Workstation")}</th><th>${__("State")}</th><th>${__("Cause")}</th>
					<th>${__("Since (sim time)")}</th><th>${__("Time in state")}</th><th>${__("OEE state")}</th>
					<th>${__("MES Machine Issue")}</th><th>${__("Allowed next")}</th></tr></thead>
				<tbody>${rows}</tbody>
			</table><div class="erpsim-workflow"></div>`);
		erpsim_render_workflow(frm, $w.find(".erpsim-workflow"));
	});
}

// Manufacturing workflow per Work Order (Phase 5): stage, operations and the next step.
function erpsim_render_workflow(frm, $box) {
	frappe.call({ method: "erpsim_session.api.workflow_status", args: { session: frm.doc.name } }).then((r) => {
		const d = r.message || {};
		const esc = frappe.utils.escape_html;
		const wos = (d.work_orders || []).map((w) => {
			const ops = (w.operations || []).map((o) =>
				`${esc(String(o.idx))} ${esc(o.operation || "")}: ${esc(o.status)} ${o.workstation ? "@ " + esc(o.workstation) : ""}
				 (${__("good")} ${o.good}, ${__("rejected")} ${o.rejected}, ${__("left")} ${o.remaining})`).join("<br>");
			const nxt = w.next ? esc(w.next.step || "") : __("none");
			const erp = (w.erpnext && w.erpnext.work_order) || {};
			return `<tr><td><a href="/app/work-order/${encodeURIComponent(w.work_order)}">${esc(w.work_order)}</a></td>
				<td>${esc(w.stage)}</td><td class="small">${ops}</td><td>${nxt}</td>
				<td>${esc(erp.status || "")} ${erp.produced_qty !== undefined ? "(" + erp.produced_qty + "/" + erp.qty + ")" : ""}</td></tr>`;
		}).join("");
		$box.html(`<p class="text-muted small">${__("Workflow events")}: ${d.workflow_event_count || 0}.
				${__("Counts consistent")}: ${d.counts_consistent ? __("yes") : __("no")}.</p>
			<table class="table table-bordered table-sm">
				<thead><tr><th>${__("Work Order")}</th><th>${__("Stage")}</th><th>${__("Operations")}</th>
					<th>${__("Next step")}</th><th>${__("ERPNext status")}</th></tr></thead>
				<tbody>${wos}</tbody></table>`);
	});
}
