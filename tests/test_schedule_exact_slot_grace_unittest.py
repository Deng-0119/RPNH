"""Regression: an explicitly selected scheduled slot owns its grace window."""
from unittest import TestCase
from unittest.mock import patch

from cpn.rpnh.schedule_cli import Schedule, invoke


class ScheduleExactSlotGraceTests(TestCase):
    def test_adjacent_due_slots_each_keep_own_inclusive_grace(self):
        schedule = Schedule("clock", (100, 101), 2)
        self.assertEqual(schedule.due(101), 101)
        self.assertTrue(schedule.eligible(100, 101))
        self.assertTrue(schedule.eligible(100, 102))
        self.assertTrue(schedule.eligible(101, 102))

    def test_ineligible_slots_do_not_enter_main_session_authority(self):
        schedule = Schedule("clock", (100, 101), 2)
        for slot, now in ((100, 103), (101, 100), (102, 102), (None, 101)):
            with self.subTest(slot=slot, now=now), \
                 patch("cpn.rpnh.schedule_cli.time.time", return_value=now), \
                 patch("cpn.rpnh.schedule_cli.inspect_main_session_root") as inspect:
                self.assertEqual(invoke(None, schedule, None, None, slot), ("not_due", None))
                inspect.assert_not_called()

    def test_adjacent_eligible_callback_reaches_exact_owner_authority(self):
        schedule = Schedule("clock", (100, 101), 2)
        boundary = OSError("unit fixture stops before any Owner access")
        for slot in (100, 101):
            with self.subTest(slot=slot), \
                 patch("cpn.rpnh.schedule_cli.time.time", return_value=101), \
                 patch("cpn.rpnh.schedule_cli.inspect_main_session_root", side_effect=boundary) as inspect:
                with self.assertRaisesRegex(OSError, "before any Owner"):
                    invoke("dummy-root", schedule, None, None, slot)
                inspect.assert_called_once_with("dummy-root")
