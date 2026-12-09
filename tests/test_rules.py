import json
import unittest
from pathlib import Path

from monitor_doctor.config import Config
from monitor_doctor.fixes import fix_monitor
from monitor_doctor.rules import audit, handles_in, health_score, metrics_in

DEMO = Path(__file__).resolve().parent.parent / "examples" / "demo_monitors.json"


def monitor(**kw):
    base = {
        "id": 1,
        "name": "test",
        "type": "metric alert",
        "query": "avg(last_5m):avg:system.cpu.user{env:prod} > 90",
        "message": "CPU high @ops@example.com",
        "tags": ["team:x", "env:prod"],
        "options": {"thresholds": {"critical": 90}},
    }
    base.update(kw)
    return base


def rule_ids(monitors, cfg=None):
    return sorted({f.rule.id for f in audit(monitors, cfg or Config())})


class HelperTests(unittest.TestCase):
    def test_metrics_in(self):
        q = "avg(last_5m):avg:aws.rds.cpuutilization{db:a} by {host} > 90"
        self.assertEqual(metrics_in(q), ["aws.rds.cpuutilization"])

    def test_handles_in(self):
        msg = "{{#is_alert}}@ops-team@example.com{{/is_alert}} and @slack-ops. mail me at a@example.org"
        self.assertEqual(handles_in(msg), ["ops-team@example.com", "slack-ops"])

    def test_handles_ignore_template_text(self):
        msg = '{{#is_exact_match "@db.is_blocking" "true"}}Blocking{{/is_exact_match}} @slack-ops'
        self.assertEqual(handles_in(msg), ["slack-ops"])

    def test_handles_ignore_attribute_names(self):
        msg = "Slow page @view.name filtered by @http.status_code:500 @slack-ops"
        self.assertEqual(handles_in(msg), ["slack-ops"])


class RuleTests(unittest.TestCase):
    def test_clean_monitor_has_no_findings(self):
        self.assertEqual(rule_ids([monitor()]), [])

    def test_md001_missing_tags(self):
        self.assertEqual(rule_ids([monitor(tags=["env:prod"])]), ["MD001"])

    def test_md002_no_handle(self):
        self.assertEqual(rule_ids([monitor(message="CPU high")]), ["MD002"])

    def test_md003_warning_only_when_critical_only(self):
        m = monitor(options={"thresholds": {"critical": 90, "warning": 80}})
        self.assertEqual(rule_ids([m]), ["MD003"])
        cfg = Config(critical_only=False)
        self.assertEqual(rule_ids([m], cfg), [])

    def test_md004_db_metric_only_in_scope_all(self):
        m = monitor(query="avg(last_5m):avg:oracle.session_count{db:x} > 500")
        self.assertEqual(rule_ids([m]), [], "default scope is connectivity only")
        cfg = Config(no_data_scope="all")
        self.assertEqual(rule_ids([m], cfg), ["MD004"])
        m["options"]["notify_no_data"] = True
        self.assertEqual(rule_ids([m], cfg), [])

    def test_md003_ignores_service_check_counts(self):
        m = monitor(type="service check", query='"http.can_connect".over("*").last(3).count_by_status()',
                    options={"thresholds": {"critical": 3, "warning": 1, "ok": 1}})
        self.assertEqual(rule_ids([m]), [])

    def test_md004_service_check(self):
        m = monitor(type="service check", query='"mysql.can_connect".over("*").last(3).count_by_status()')
        self.assertIn("MD004", rule_ids([m]))

    def test_md005_eval_delay(self):
        m = monitor(query="avg(last_15m):avg:azure.vm.status{*} < 1")
        self.assertEqual(rule_ids([m]), ["MD005"])
        m["options"]["evaluation_delay"] = 900
        self.assertEqual(rule_ids([m]), [])

    def test_md006_muted_forever(self):
        m = monitor(options={"thresholds": {"critical": 90}, "silenced": {"*": None}})
        self.assertEqual(rule_ids([m]), ["MD006"])
        m["options"]["silenced"] = {"*": 1999999999}
        self.assertEqual(rule_ids([m]), [])

    def test_md007_grouped_without_variables(self):
        m = monitor(query="avg(last_5m):avg:system.cpu.user{*} by {host} > 90")
        self.assertEqual(rule_ids([m]), ["MD007"])
        m["message"] = "{{#is_alert}}CPU high{{/is_alert}} @ops@example.com"
        self.assertEqual(rule_ids([m]), ["MD007"])
        m["message"] = "CPU high on {{host.name}} @ops@example.com"
        self.assertEqual(rule_ids([m]), [])

    def test_md008_allowed_handles(self):
        cfg = Config(allowed_handles=["@slack-ops"])
        self.assertEqual(rule_ids([monitor()], cfg), ["MD008"])
        cfg = Config(allowed_handles=["ops@example.com"])
        self.assertEqual(rule_ids([monitor()], cfg), [])
        cfg = Config(allowed_handles=["*@example.com"])
        self.assertEqual(rule_ids([monitor()], cfg), [])

    def test_md009_duplicates_ignore_whitespace(self):
        a = monitor(id=1)
        b = monitor(id=2, query=a["query"].replace(" > ", "  >  "))
        self.assertEqual(rule_ids([a, b]), ["MD009"])

    def test_md009_skips_synthetics_without_query(self):
        a = monitor(id=1, type="synthetics alert", query="no_query")
        b = monitor(id=2, type="synthetics alert", query="no_query")
        self.assertEqual(rule_ids([a, b]), [])

    def test_disabled_rules(self):
        cfg = Config(disabled_rules=["md001"])
        self.assertEqual(rule_ids([monitor(tags=[])], cfg), [])

    def test_health_score(self):
        ms = [monitor(id=1), monitor(id=2, message="no handle", query="avg(last_5m):avg:system.load.1{*} > 9")]
        # 100 and 100-30 (one high finding) -> average 85
        self.assertEqual(health_score(ms, audit(ms, Config())), 85)


class FixTests(unittest.TestCase):
    def test_fix_monitor(self):
        cfg = Config(fix_tags={"team": "platform"}, fix_notification_handle="ops@example.com")
        m = monitor(
            id=7, tags=["env:prod"], message="CPU high", created="2026-01-01",
            options={"thresholds": {"critical": 90, "warning": 80}},
        )
        fixed, notes = fix_monitor(m, {"MD001", "MD002", "MD003", "MD004", "MD005"}, cfg)
        self.assertIn("team:platform", fixed["tags"])
        self.assertIn("@ops@example.com", fixed["message"])
        self.assertNotIn("warning", fixed["options"]["thresholds"])
        self.assertTrue(fixed["options"]["notify_no_data"])
        self.assertEqual(fixed["options"]["evaluation_delay"], 300)
        self.assertNotIn("id", fixed)
        self.assertNotIn("created", fixed)
        self.assertEqual(len(notes), 5)
        self.assertEqual(m["tags"], ["env:prod"], "original must not change")


class DemoTests(unittest.TestCase):
    def test_demo_triggers_every_rule(self):
        monitors = json.loads(DEMO.read_text())
        cfg = Config(allowed_handles=["ops-team@example.com", "slack-ops", "slack-db-alerts"])
        self.assertEqual(rule_ids(monitors, cfg), [f"MD00{i}" for i in range(1, 10)])
        clean = {m["id"] for m in monitors} - {f.monitor_id for f in audit(monitors, cfg)}
        self.assertEqual(clean, {1001, 1008})


if __name__ == "__main__":
    unittest.main()
