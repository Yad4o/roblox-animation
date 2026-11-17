"""Unit tests for stage_logic.py (plain python):  python pipeline/test_stage_logic.py"""
import math, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage_logic as SL

MARKS = {"a": (0.0, 0.0), "b": (12.0, 0.0), "c": (0.0, 9.0)}
mark = lambda n: MARKS[n]
FPS = 30


class Waypoints(unittest.TestCase):
    def test_standing_character_has_one_waypoint(self):
        w = SL.motion_waypoints({"action": "talk"}, (1, 2), mark, FPS)
        self.assertEqual(w, [(0.0, (1.0, 2.0))])
        self.assertEqual(SL.path_length(w), 0)

    def test_run_to_mark(self):
        w = SL.motion_waypoints({"action": "run_to", "to": "b"}, (0, 0), mark, FPS)
        self.assertAlmostEqual(SL.path_length(w), 12.0)
        t_end = w[-1][0]
        frames = round(12 / SL.RUN_SPEED * FPS)
        self.assertAlmostEqual(t_end, (SL.TURN_FRAMES + frames) / FPS)
        # halfway through the motion the character is halfway there
        mid = SL.position_at(w, (SL.TURN_FRAMES / FPS + t_end) / 2)
        self.assertAlmostEqual(mid[0], 6.0, delta=0.2)

    def test_to_offset_and_chained_changes(self):
        c = {"action": "idle", "changes": [{"at": 1.0, "action": "walk_to", "to_offset": [6, 0]},
                                           {"at": 3.0, "action": "run_to", "to": "c"}]}
        w = SL.motion_waypoints(c, (0, 0), mark, FPS)
        self.assertEqual(SL.position_at(w, 0.5), (0.0, 0.0))
        self.assertAlmostEqual(SL.position_at(w, 2.9)[0], 6.0)       # arrived after 1 s walk
        self.assertAlmostEqual(SL.position_at(w, 10.0)[1], 9.0)      # ends on mark c
        times = [t for t, _ in w]
        self.assertEqual(times, sorted(times))

    def test_walk_in_starts_off_to_the_side(self):
        w = SL.motion_waypoints({"action": "walk_in", "from": "left"}, (4, 0), mark, FPS)
        self.assertEqual(SL.position_at(w, 0.0), (-6.0, 0.0))
        self.assertAlmostEqual(SL.position_at(w, 99)[0], 4.0)

    def test_walk_out_right(self):
        w = SL.motion_waypoints({"action": "run_out", "to_side": "right"}, (0, 0), mark, FPS)
        self.assertAlmostEqual(SL.position_at(w, 99)[0], 14.0)

    def test_zero_distance_walk_is_ignored(self):
        w = SL.motion_waypoints({"action": "walk_to", "to": "a"}, (0, 0), mark, FPS)
        self.assertEqual(len(w), 1)


class Follow(unittest.TestCase):
    def test_samples_cover_shot_and_are_dense_while_moving(self):
        w = SL.motion_waypoints({"action": "run_to", "to": "b"}, (0, 0), mark, FPS)
        s = SL.follow_samples(w, 3.0, step=0.2)
        ts = [t for t, _ in s]
        self.assertEqual(ts[0], 0.0)
        self.assertEqual(ts[-1], 3.0)
        gaps = [b - a for a, b in zip(ts, ts[1:])]
        self.assertLessEqual(max(gaps), 1.9)          # idle stretch may be long, motion is not
        moving = [(t, p) for t, p in s if 0.14 < t < 1.1]
        self.assertGreaterEqual(len(moving), 4)
        # a camera following those samples never lags more than one step behind the runner
        xs = [p[0] for _, p in s]
        self.assertEqual(xs, sorted(xs))

    def test_camera_speed_matches_runner(self):
        w = SL.motion_waypoints({"action": "run_to", "to": "b"}, (0, 0), mark, FPS)
        s = SL.follow_samples(w, 3.0, step=0.2)
        speeds = [abs(b[1][0] - a[1][0]) / (b[0] - a[0]) for a, b in zip(s, s[1:]) if b[0] - a[0] < 0.3 and b[1][0] != a[1][0]]
        self.assertTrue(speeds)
        for v in speeds:
            self.assertAlmostEqual(v, SL.RUN_SPEED, delta=1.5)


class Nudge(unittest.TestCase):
    cam = (0.0, -10.0, 5.0)

    def test_prop_in_front_of_character_is_shifted_aside(self):
        # character at origin, head at z=4.6; giant fridge-like prop halfway, radius 2
        sh = SL.shift_out_of_line((0.3, -5.0), 2.0, 0.0, 10.0, self.cam, (0.0, 0.0, 4.6))
        self.assertIsNotNone(sh)
        nx, ny = 0.3 + sh[0], -5.0 + sh[1]
        # after the shift the sight line clears the cylinder by the clearance
        self.assertGreaterEqual(abs(nx), 2.0 + 1.0 - 1e-6)

    def test_prop_behind_character_is_left_alone(self):
        self.assertIsNone(SL.shift_out_of_line((0.0, 4.0), 2.0, 0.0, 10.0, self.cam, (0.0, 0.0, 4.6)))

    def test_prop_beside_is_left_alone(self):
        self.assertIsNone(SL.shift_out_of_line((6.0, -5.0), 2.0, 0.0, 10.0, self.cam, (0.0, 0.0, 4.6)))

    def test_low_prop_does_not_hide_the_head(self):
        self.assertIsNone(SL.shift_out_of_line((0.0, -5.0), 1.0, 0.0, 1.5, self.cam, (0.0, 0.0, 4.6)))

    def test_dead_centre_still_moves(self):
        sh = SL.shift_out_of_line((0.0, -5.0), 1.5, 0.0, 10.0, self.cam, (0.0, 0.0, 4.6))
        self.assertIsNotNone(sh)
        self.assertGreater(math.hypot(*sh), 1.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
