"""
Pure-Python staging helpers (no Blender / mathutils), so they can be unit-tested with plain python:

    python pipeline/test_stage_logic.py

episode.py uses them to
  * predict where a character walks / runs inside a shot (motion_waypoints) so the camera can follow
    the real motion instead of drifting linearly (follow_samples),
  * shift a world prop that stands between the camera and a character (shift_out_of_line).

Points are (x, y) or (x, y, z) tuples in studs.
"""
import math

WALK_SPEED = 6.0     # studs / second (must match roblox_motions.WALK_SPEED)
RUN_SPEED = 11.0     # studs / second (must match roblox_motions.RUN_SPEED)
TURN_FRAMES = 4      # walk_to turns to face the target for this many frames before moving
MOVES = ("walk_to", "run_to", "walk_in", "walk_out", "run_out")


def _dist(a, b):
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _segment(t0, a, b, speed, fps):
    """Waypoints of one walk_to: turn in place, then move at `speed`. Returns (waypoints, end_time)."""
    d = _dist(a, b)
    if d < 1e-3:
        return [], t0
    frames = max(4, round(d / speed * fps))
    ts = t0 + TURN_FRAMES / fps
    te = ts + frames / fps
    return [(ts, a), (te, b)], te


def motion_waypoints(c, start, mark_xy, fps):
    """
    Predict a cast entry's movement inside its shot.

    c        the shots.json cast entry (action, changes, to, to_offset, to_dx, to_dy, from, to_side)
    start    (x, y) world position at shot start (mark + dx/dy)
    mark_xy  function(mark_name) -> (x, y) world position of a mark in this shot's set
    fps      frames per second

    Returns [(t_seconds, (x, y)), ...] sorted by time (first entry = start at t=0); a single entry
    means the character stays where it is.
    """
    acts = [(0.0, c.get("action", "idle"), c)]
    acts += [(float(ch["at"]), ch["action"], ch) for ch in c.get("changes", []) if ch.get("action")]
    acts.sort(key=lambda x: x[0])
    cur = (float(start[0]), float(start[1]))
    wps = [(0.0, cur)]
    for t0, act, a in acts:
        if act not in MOVES:
            continue
        running = act in ("run_to", "run_out")
        speed = RUN_SPEED if running else WALK_SPEED
        if act in ("walk_to", "run_to"):
            if a.get("to"):
                m = mark_xy(a["to"])
                tgt = (m[0] + a.get("to_dx", 0.0), m[1] + a.get("to_dy", 0.0))
            else:
                off = a.get("to_offset", [0, 6])
                tgt = (cur[0] + off[0], cur[1] + off[1])
            seg, _ = _segment(t0, cur, tgt, speed, fps)
            if seg:
                wps += [(t0, cur)] + seg
                cur = tgt
        elif act == "walk_in":
            side = a.get("from", "left")
            sx = {"left": -10.0, "right": 10.0}.get(side, 0.0)
            sy = 9.0 if side == "back" else 0.0
            begin = (cur[0] + sx, cur[1] + sy)
            seg, _ = _segment(t0, begin, cur, WALK_SPEED, fps)
            if seg:
                if t0 <= 1e-6:
                    wps = []          # the character appears off to the side at shot start
                wps += [(t0, begin)] + seg
        elif act in ("walk_out", "run_out"):
            side = a.get("to_side", "right")
            tgt = (cur[0] + (14.0 if side == "right" else -14.0), cur[1])
            seg, _ = _segment(t0, cur, tgt, speed, fps)
            if seg:
                wps += [(t0, cur)] + seg
                cur = tgt
    wps.sort(key=lambda w: w[0])
    return wps


def path_length(wps):
    return sum(_dist(wps[i][1], wps[i + 1][1]) for i in range(len(wps) - 1))


def position_at(wps, t):
    if t <= wps[0][0]:
        return wps[0][1]
    for (ta, a), (tb, b) in zip(wps, wps[1:]):
        if t <= tb:
            if tb - ta < 1e-6:
                return b
            u = (t - ta) / (tb - ta)
            return (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u)
    return wps[-1][1]


def follow_samples(wps, dur, step=0.2):
    """[(t, (x, y))] camera key times: every waypoint time plus `step` seconds inside moving stretches."""
    times = {0.0, round(dur, 3)}
    for (ta, a), (tb, b) in zip(wps, wps[1:]):
        if _dist(a, b) > 1e-3 and tb > ta:
            times.add(round(min(max(ta, 0.0), dur), 3))
            times.add(round(min(max(tb, 0.0), dur), 3))
            t = ta + step
            while t < tb - 1e-6:
                times.add(round(min(max(t, 0.0), dur), 3))
                t += step
    return [(t, position_at(wps, t)) for t in sorted(times)]


def shift_out_of_line(center, radius, z0, z1, cam, pt, clearance=1.0):
    """
    A vertical cylinder (centre (x, y), radius, z range z0..z1) stands between the camera and a
    point on a character if the cam->pt segment passes within `radius + clearance` of its axis
    (seen from above) at a height the cylinder covers. Returns the (dx, dy) shift that moves the
    cylinder sideways out of the sight line, or None if it does not block.
    """
    ax, ay, az = cam
    bx, by, bz = pt
    vx, vy = bx - ax, by - ay
    vv = vx * vx + vy * vy
    if vv < 1e-9:
        return None
    u = ((center[0] - ax) * vx + (center[1] - ay) * vy) / vv
    if not 0.02 < u < 0.98:
        return None                      # beside or behind: cannot hide the point
    z = az + (bz - az) * u
    if z < z0 - 0.3 or z > z1 + 0.3:
        return None                      # the sight line passes over / under it
    px, py = ax + vx * u, ay + vy * u
    dx, dy = center[0] - px, center[1] - py
    d = math.hypot(dx, dy)
    need = radius + clearance
    if d >= need:
        return None
    if d < 1e-6:                         # dead centre: step to the camera's right
        n = math.sqrt(vv)
        dx, dy, d = vy / n, -vx / n, 1.0
    k = (need - d) / d
    return (dx * k, dy * k)
