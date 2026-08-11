"""
Crowd Anomaly & Behavior Analytics Engine
Detects: stampede/panic, high-density, fallen persons, social distancing violations
"""
import cv2
import numpy as np
import time
import datetime
from collections import deque


class AnomalyEngine:
    def __init__(self):
        self._prev_gray = None
        self._velocity_history = deque(maxlen=30)
        self._baseline_samples = deque(maxlen=300)
        self._velocity_baseline = 0.0
        self._last_stampede_alert = 0
        self._last_density_alert = 0
        self._last_fallen_alert = 0
        self._alert_cooldown = 10.0
        self.stampede_velocity_multiplier = 3.0
        self.fallen_aspect_ratio = 1.8
        self.social_distance_px = 80

    def analyze_frame(self, frame, people, frame_shape):
        anomalies = []
        now = time.time()
        stampede = self._detect_stampede(frame, now)
        if stampede:
            anomalies.append(stampede)
        density = self._detect_high_density(people, frame_shape, now)
        if density:
            anomalies.append(density)
        fallen = self._detect_fallen_person(people, now)
        if fallen:
            anomalies.extend(fallen)
        violations = self._detect_social_distance_violations(people)
        return anomalies, violations

    def _detect_stampede(self, frame, now):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (21, 21), 0)
        if self._prev_gray is None:
            self._prev_gray = gray
            return None
        flow = cv2.calcOpticalFlowFarneback(self._prev_gray, gray, None, 0.5, 3, 15, 3, 5, 1.2, 0)
        self._prev_gray = gray
        mag, _ = cv2.cartToPolar(flow[..., 0], flow[..., 1])
        avg_velocity = float(np.mean(mag))
        self._velocity_history.append(avg_velocity)
        self._baseline_samples.append(avg_velocity)
        if len(self._baseline_samples) >= 30:
            self._velocity_baseline = float(np.mean(self._baseline_samples))
        if (self._velocity_baseline > 0.1 and
                avg_velocity > self._velocity_baseline * self.stampede_velocity_multiplier and
                now - self._last_stampede_alert > self._alert_cooldown):
            self._last_stampede_alert = now
            return {
                "type": "stampede_warning", "severity": "critical",
                "message": f"Sudden crowd motion spike! Vel: {avg_velocity:.1f} (base: {self._velocity_baseline:.1f})",
                "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "velocity": round(avg_velocity, 2), "baseline": round(self._velocity_baseline, 2)
            }
        return None

    def _detect_high_density(self, people, frame_shape, now):
        if len(people) < 3:
            return None
        cell_w, cell_h = 160, 120
        grid = {}
        for p in people:
            cx, cy = p["centroid"]
            key = (cx // cell_w, cy // cell_h)
            grid[key] = grid.get(key, 0) + 1
        if grid:
            max_cell = max(grid.values())
            if max_cell >= 5 and now - self._last_density_alert > self._alert_cooldown:
                self._last_density_alert = now
                return {
                    "type": "high_density", "severity": "warning",
                    "message": f"High crowd density: {max_cell} people in concentrated area",
                    "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "max_density": max_cell
                }
        return None

    def _detect_fallen_person(self, people, now):
        if now - self._last_fallen_alert < self._alert_cooldown:
            return []
        fallen = []
        for p in people:
            x1, y1, x2, y2 = p["bbox"]
            w, h = x2 - x1, y2 - y1
            if h > 0:
                ar = w / h
                if ar > self.fallen_aspect_ratio and w > 60:
                    self._last_fallen_alert = now
                    fallen.append({
                        "type": "fallen_person", "severity": "critical",
                        "message": f"Possible fallen person (ID: {p['id']})",
                        "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "person_id": p["id"], "aspect_ratio": round(ar, 2)
                    })
                    break
        return fallen

    def _detect_social_distance_violations(self, people):
        violations = []
        n = len(people)
        for i in range(n):
            for j in range(i + 1, n):
                cx1, cy1 = people[i]["centroid"]
                cx2, cy2 = people[j]["centroid"]
                dist = np.sqrt((cx1 - cx2) ** 2 + (cy1 - cy2) ** 2)
                if dist < self.social_distance_px:
                    violations.append({"person_a": people[i]["id"], "person_b": people[j]["id"], "distance_px": round(float(dist), 1)})
        return violations

    def get_motion_stats(self):
        return {
            "current_velocity": round(float(self._velocity_history[-1]), 2) if self._velocity_history else 0,
            "baseline_velocity": round(self._velocity_baseline, 2),
            "velocity_history": [round(v, 2) for v in list(self._velocity_history)]
        }


anomaly_engines = {}

def get_engine(camera_id: str) -> AnomalyEngine:
    if camera_id not in anomaly_engines:
        anomaly_engines[camera_id] = AnomalyEngine()
    return anomaly_engines[camera_id]
