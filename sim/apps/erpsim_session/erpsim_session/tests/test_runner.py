"""Unit tests for Phase 12: the runner service's own site check (runner.site_problems), which runs before the runner
connects to anything. No Frappe needed.

    python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session -v
"""
import json
import os
import tempfile
import unittest

from erpsim_session import runner


def sites(site="sim.localhost", cfg=None, sentinel=True):
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, site))
    if cfg is not None:
        with open(os.path.join(d, site, "site_config.json"), "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
    if sentinel:
        open(os.path.join(d, runner.SENTINEL), "w").close()
    return d


SIM_CFG = {"db_name": "_erpsim_sim", "simulation_environment": 1}


class SiteCheck(unittest.TestCase):
    def test_the_sim_site_passes(self):
        self.assertEqual(runner.site_problems(sites(cfg=SIM_CFG), "sim.localhost"), [])

    def test_the_live_site_name_is_refused(self):
        self.assertIn("site is the live site", runner.site_problems(sites("frontend", SIM_CFG), "frontend"))

    def test_the_live_db_is_refused(self):
        p = runner.site_problems(sites(cfg={"db_name": "_3b87344c91a8f6dd", "simulation_environment": 1}),
                                 "sim.localhost")
        self.assertTrue(any("not the sim DB" in x for x in p))

    def test_no_sentinel_or_flag_is_refused(self):
        self.assertTrue(runner.site_problems(sites(cfg=SIM_CFG, sentinel=False), "sim.localhost"))
        self.assertTrue(runner.site_problems(sites(cfg={"db_name": "_erpsim_sim"}), "sim.localhost"))

    def test_missing_config_is_refused(self):
        self.assertIn("no readable site_config.json", runner.site_problems(sites(cfg=None), "sim.localhost"))


if __name__ == "__main__":
    unittest.main()
