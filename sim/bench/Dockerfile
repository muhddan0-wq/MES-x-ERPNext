# erpsim bench image: the live v16 bench image plus everything the live container gained after the
# image was built. erpsim.py build-context copies those parts read-only from comp_demo-bench-1 and from
# the host repos that are bind-mounted into it, then builds this file against that context
# (F:\ERPsessions\erpsim\build). Nothing here is written back to the live stack.
# 2026-12-07 (BIL AI): moved from comp_demo-bench:v16-live (Frappe/ERPNext 16.35) to the image live runs now,
# Frappe 16.62 / ERPNext 16.61, which ships Frappe Flow. Rollback image: erpsim-bench:v16-pre-bil.
# The 16.61 image puts the frappe user (uid 1000) in group root (gid 0), so ownership below is 1000:0.
FROM comp_demo-bench:v16.61-live

USER root
# The image bakes older barcode_shrdc / item_tracking copies; the live container runs the bind-mounted
# host repos instead. Replace them so the sim runs the same code as the live site.
RUN rm -rf /home/frappe/frappe-bench/apps/barcode_shrdc /home/frappe/frappe-bench/apps/item_tracking
COPY --chown=1000:0 apps/ /home/frappe/frappe-bench/apps/
# Python packages pip-installed into the live container's writable layer (eu_einvoice dependencies,
# chat_widget metadata). dsh_bridge (the DSH assistant) is retired and deliberately not copied.
COPY --chown=1000:0 site-packages/ /home/frappe/frappe-bench/env/lib/python3.14/site-packages/
COPY --chown=1000:0 start.sh /home/frappe/erpsim-start.sh
COPY --chown=1000:0 apps.txt /home/frappe/erpsim-apps.txt
RUN chmod 755 /home/frappe/erpsim-start.sh \
 && cd /home/frappe/frappe-bench \
 && for app in $(cat /home/frappe/erpsim-apps.txt); do \
      echo "/home/frappe/frappe-bench/apps/$app" > env/lib/python3.14/site-packages/$app.pth; \
      if [ -d "apps/$app/$app/public" ]; then ln -sfn "../apps/$app/$app/public" "assets/$app"; fi; \
    done \
 && chown 1000:0 env/lib/python3.14/site-packages/*.pth \
 && chown -h 1000:0 assets/*

# The simulator's own apps from this repo (sim/apps, listed in sim-apps.txt), in their own layer so a change
# to them rebuilds only this. Installed on the sim site only (erpsim.py install_sim_apps); never on live.
COPY --chown=1000:0 sim-apps/ /home/frappe/frappe-bench/apps/
COPY --chown=1000:0 sim-apps.txt /home/frappe/erpsim-sim-apps.txt
RUN cd /home/frappe/frappe-bench \
 && for app in $(cat /home/frappe/erpsim-sim-apps.txt); do \
      echo "/home/frappe/frappe-bench/apps/$app" > env/lib/python3.14/site-packages/$app.pth; \
      chown 1000:0 env/lib/python3.14/site-packages/$app.pth; \
    done

# Libraries from this repo that the sim apps import but that are NOT installed on the sim site (sim-libs.txt).
# Phase 9 put repos/mes_oee here (import-only); since Phase 11 mes_oee is a sim app in the layer above, installed on
# sim.localhost, and this list is empty, so the engine is never on sys.path twice.
COPY --chown=1000:0 sim-libs/ /home/frappe/erpsim-libs/
COPY --chown=1000:0 sim-libs.txt /home/frappe/erpsim-sim-libs.txt
RUN cd /home/frappe/frappe-bench \
 && for lib in $(cat /home/frappe/erpsim-sim-libs.txt); do \
      echo "/home/frappe/erpsim-libs/$lib" > env/lib/python3.14/site-packages/erpsim-lib-$lib.pth; \
      chown 1000:0 env/lib/python3.14/site-packages/erpsim-lib-$lib.pth; \
    done

LABEL erpsim.image="1" erpsim.base="comp_demo-bench:v16.61-live"
USER frappe
WORKDIR /home/frappe/frappe-bench
CMD ["/home/frappe/erpsim-start.sh"]
