"""
Directional Tripwire & Entry/Exit Counter
Implements interactive directional vector counting lines for entry/exit counting.
"""
import numpy as np
import time
import datetime


class TripwireLine:
    """A directional counting line with entry/exit tracking"""
    def __init__(self, line_id, name, pt1, pt2, direction_vector=None):
        self.line_id = line_id
        self.name = name
        self.pt1 = tuple(pt1)  # (x, y)
        self.pt2 = tuple(pt2)  # (x, y)
        # Direction vector for determining entry vs exit
        if direction_vector:
            self.direction = np.array(direction_vector, dtype=np.float32)
        else:
            dx = pt2[0] - pt1[0]
            dy = pt2[1] - pt1[1]
            self.direction = np.array([-dy, dx], dtype=np.float32)
            norm = np.linalg.norm(self.direction)
            if norm > 0:
                self.direction /= norm

        self.entry_count = 0
        self.exit_count = 0
        self.crossed_ids = {}  # track_id -> last_side (+1 or -1)

    def check_crossing(self, track_id, centroid):
        cx, cy = centroid
        side = self._get_side(cx, cy)
        if side == 0:
            return None

        prev_side = self.crossed_ids.get(track_id, 0)
        if prev_side != 0 and prev_side != side:
            if side > 0:
                self.entry_count += 1
                self.crossed_ids[track_id] = side
                return "entry"
            else:
                self.exit_count += 1
                self.crossed_ids[track_id] = side
                return "exit"

        self.crossed_ids[track_id] = side
        return None

    def _get_side(self, x, y):
        line_vec = np.array([self.pt2[0] - self.pt1[0], self.pt2[1] - self.pt1[1]], dtype=np.float32)
        point_vec = np.array([x - self.pt1[0], y - self.pt1[1]], dtype=np.float32)
        cross = line_vec[0] * point_vec[1] - line_vec[1] * point_vec[0]
        if abs(cross) < 1e-6:
            return 0
        return 1 if cross > 0 else -1

    def get_stats(self):
        return {
            "line_id": self.line_id,
            "name": self.name,
            "pt1": list(self.pt1),
            "pt2": list(self.pt2),
            "entry_count": self.entry_count,
            "exit_count": self.exit_count,
            "net_flow": self.entry_count - self.exit_count
        }


class TripwireManager:
    """Manages multiple tripwire lines"""
    def __init__(self):
        self.lines = {}
        self._next_id = 1

    def add_line(self, name, pt1, pt2, direction_vector=None):
        line_id = f"tw_{self._next_id}"
        self._next_id += 1
        line = TripwireLine(line_id, name, pt1, pt2, direction_vector)
        self.lines[line_id] = line
        return line

    def remove_line(self, line_id):
        return self.lines.pop(line_id, None) is not None

    def process_people(self, people):
        events = []
        for p in people:
            for line in self.lines.values():
                result = line.check_crossing(p["id"], p["centroid"])
                if result:
                    events.append({
                        "type": f"tripwire_{result}",
                        "line_name": line.name,
                        "person_id": p["id"],
                        "direction": result,
                        "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    })
        return events

    def get_all_stats(self):
        return [line.get_stats() for line in self.lines.values()]

    def get_totals(self):
        total_entry = sum(l.entry_count for l in self.lines.values())
        total_exit = sum(l.exit_count for l in self.lines.values())
        return {"entry": total_entry, "exit": total_exit, "net": total_entry - total_exit}


# Per-camera tripwire managers
tripwire_managers = {}

def get_manager(camera_id: str) -> TripwireManager:
    if camera_id not in tripwire_managers:
        tripwire_managers[camera_id] = TripwireManager()
    return tripwire_managers[camera_id]
