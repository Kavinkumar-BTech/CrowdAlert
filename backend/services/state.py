"""
Centralized State Module for CrowdAlert Enterprise
Holds shared real-time counts, per-camera state, anomaly logs, and history
"""
import threading
import time

# === Global Aggregated State ===
live_count = {
    "total_people": 0,
    "zones": {},
    "heat_intensity_history": [],
    "heat_timestamps": []
}

latest_frame = None
history_log = []

# === Multi-Camera State ===
camera_states = {}  # camera_id -> { frame, people, zones, fps, anomalies }

# === Anomaly Alert Feed ===
anomaly_feed = []  # Recent anomalies across all cameras (max 100)
MAX_ANOMALY_FEED = 100

# === Tripwire Totals ===
tripwire_totals = {"entry": 0, "exit": 0, "net": 0}

# === Social Distance Violations ===
social_distance_violations = 0

# === Performance Metrics ===
metrics = {
    "uptime_start": time.time(),
    "total_frames_processed": 0,
    "avg_inference_ms": 0,
    "ws_connections": 0
}

# Thread lock for state updates
_lock = threading.Lock()


def update_camera_state(camera_id, frame=None, people=None, zone_counts=None, 
                         fps=0.0, anomalies=None, tripwire=None):
    """Thread-safe update of per-camera state"""
    with _lock:
        if camera_id not in camera_states:
            camera_states[camera_id] = {
                "frame": None, "people": [], "zone_counts": {},
                "fps": 0.0, "anomalies": [], "tripwire": {"entry": 0, "exit": 0}
            }
        
        cs = camera_states[camera_id]
        if frame is not None:
            cs["frame"] = frame
        if people is not None:
            cs["people"] = people
        if zone_counts is not None:
            cs["zone_counts"] = zone_counts
        cs["fps"] = fps
        if anomalies:
            cs["anomalies"] = anomalies
            for a in anomalies:
                anomaly_feed.append(a)
                if len(anomaly_feed) > MAX_ANOMALY_FEED:
                    anomaly_feed.pop(0)
        if tripwire:
            cs["tripwire"] = tripwire


def get_aggregated_telemetry():
    """Get aggregated telemetry across all cameras"""
    with _lock:
        data = live_count.copy()
        data["anomaly_feed"] = anomaly_feed[-20:]
        data["tripwire_totals"] = tripwire_totals
        data["social_distance_violations"] = social_distance_violations
        data["active_cameras"] = len(camera_states)
        data["camera_fps"] = {
            cid: cs.get("fps", 0) for cid, cs in camera_states.items()
        }
        return data
