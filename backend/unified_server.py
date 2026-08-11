"""
Unified CrowdAlert Enterprise Server
Combines API server + multi-camera video processing with anomaly detection,
tripwire counting, and robust demo mode fallback.
"""
import sys
import os
import threading
import cv2
import datetime
import time
import json
import uvicorn
import numpy as np

# Setup paths
backend_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(backend_dir, 'services'))
sys.path.insert(0, os.path.join(backend_dir, 'models'))
sys.path.insert(0, os.path.join(backend_dir, 'auth'))

print("=" * 60)
print("[CONFIG] Loading CrowdAlert Enterprise modules...")
print("=" * 60)

# Import modules
from app import app
import state
import camera_feed as cam
import tracking as tr
import zones as zn
import database as db
from anomaly_engine import get_engine as get_anomaly_engine
from tripwire import get_manager as get_tripwire_manager

print("[SUCCESS] All enterprise modules loaded")


class CrowdSimulator:
    """Detects actual humans once on the base image and serves statically"""
    def __init__(self, base_image_path):
        self.img = cv2.imread(base_image_path)
        if self.img is None:
            self.img = np.zeros((720, 1280, 3), dtype=np.uint8)
            cv2.putText(self.img, "CrowdAlert Enterprise - Simulation Mode", (150, 360),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 242, 255), 3)
            self.detected_people = []
        else:
            self.img = cv2.resize(self.img, (1280, 720))
            print("[SIMULATOR] Detecting humans in base image...")
            try:
                self.detected_people = tr.track_people(self.img)
                print(f"[SIMULATOR] Detected {len(self.detected_people)} humans.")
            except Exception as e:
                print(f"[SIMULATOR] Detection error: {e}")
                self.detected_people = []

    def next_frame(self):
        return self.img.copy(), self.detected_people


def video_processing_loop():
    """Main video processing loop with anomaly detection and tripwire counting"""
    print("=" * 60)
    print("[VIDEO] Starting enterprise video processing...")
    print("=" * 60)

    zn.load_zones()
    print("[SUCCESS] Zones loaded")

    demo_mode = False
    simulator = None
    camera_ok = False
    camera_id = "cam_primary"

    # Initialize anomaly engine and tripwire manager for primary camera
    anomaly_engine = get_anomaly_engine(camera_id)
    tripwire_mgr = get_tripwire_manager(camera_id)

    # Start camera (same priority chain: webcam -> video file -> simulator)
    try:
        if os.environ.get("DEMO_MODE", "false").lower() == "true":
            raise Exception("Force Demo Mode via env var")
        cam.start_camera(0)
        time.sleep(0.5)
        frame = cam.get_camera_frame()
        if frame is not None and np.mean(frame) >= 2.0:
            print("[SUCCESS] Camera started and active")
            camera_ok = True
        else:
            print("[WARNING] Camera returns blank frames. Releasing...")
            cam.stop_camera()
    except Exception as e:
        print(f"[WARNING] Physical camera failed: {e}")

    if not camera_ok:
        print("[VIDEO] Trying video file fallback...")
        try:
            video_path = os.path.join(backend_dir, "videos", "sam1.mp4")
            cam.start_camera(video_path)
            frame = cam.get_camera_frame()
            if frame is not None:
                print(f"[SUCCESS] Video file loaded: {video_path}")
                camera_ok = True
            else:
                cam.stop_camera()
        except Exception as e2:
            print(f"[ERROR] Video file failed: {e2}")

    if not camera_ok:
        print("[FALLBACK] Starting CrowdAlert Demo Simulator...")
        demo_mode = True
        image_path = os.path.join(backend_dir, "images", "img1.jpg")
        simulator = CrowdSimulator(image_path)
        print("[SUCCESS] Simulation Engine running")

    print("[SUCCESS] Video processing started")
    print("=" * 60)

    frame_count = 0

    while True:
        try:
            t_start = time.time()

            if demo_mode:
                frame, people = simulator.next_frame()
            else:
                frame = cam.get_camera_frame()
                if frame is None:
                    time.sleep(0.1)
                    continue
                frame = cv2.resize(frame, (1280, 720))
                people = tr.track_people(frame)

            frame_count += 1
            state.metrics["total_frames_processed"] = frame_count

            # ---- Core Zone Analysis ----
            zn.update_heatmap(people, frame.shape, log_history=(frame_count % 30 == 0))
            zn.count_people_in_zones(people)
            counts = zn.get_counts_for_api()

            # ---- Anomaly Detection ----
            anomalies = []
            violations = []
            if not demo_mode and frame_count % 3 == 0:  # Run every 3rd frame for perf
                anomalies, violations = anomaly_engine.analyze_frame(frame, people, frame.shape)

            # ---- Tripwire Processing ----
            tw_events = tripwire_mgr.process_people(people)
            tw_totals = tripwire_mgr.get_totals()

            # ---- Update Global State ----
            state.live_count.update(counts)
            state.social_distance_violations = len(violations)
            state.tripwire_totals = tw_totals

            # Update per-camera state
            state.update_camera_state(
                camera_id,
                frame=frame,
                people=people,
                zone_counts=counts.get("zones", {}),
                fps=frame_count / max(time.time() - state.metrics["uptime_start"], 1),
                anomalies=anomalies,
                tripwire=tw_totals
            )

            # ---- Draw Overlays ----
            zn.draw_all_zones(frame)
            zn.draw_zone_count_display(frame)

            # Draw bounding boxes
            for p in people:
                x1, y1, x2, y2 = p["bbox"]
                cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 136), 2)
                cv2.putText(frame, f"ID:{p['id']}", (x1, y1 - 10),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 136), 2)

            # Draw social distance violations
            for v in violations:
                for p in people:
                    if p["id"] in (v["person_a"], v["person_b"]):
                        x1, y1, x2, y2 = p["bbox"]
                        cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 0, 255), 2)

            # Draw tripwire lines
            for line in tripwire_mgr.lines.values():
                cv2.line(frame, line.pt1, line.pt2, (255, 0, 255), 2)
                mid_x = (line.pt1[0] + line.pt2[0]) // 2
                mid_y = (line.pt1[1] + line.pt2[1]) // 2
                cv2.putText(frame, f"{line.name} E:{line.entry_count} X:{line.exit_count}",
                            (mid_x - 60, mid_y - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 255), 2)

            # Draw anomaly alerts on frame
            if anomalies:
                for i, a in enumerate(anomalies[:2]):
                    color = (0, 0, 255) if a.get("severity") == "critical" else (0, 165, 255)
                    cv2.putText(frame, f"⚠ {a['type'].upper()}", (20, 680 - i * 30),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)

            # Update global frame
            state.latest_frame = frame.copy()

            # ---- History Logging ----
            if frame_count % 30 == 0:
                entry = {
                    "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "total_people": counts["total_people"]
                }
                entry.update(counts["zones"])
                state.history_log.append(entry)
                if len(state.history_log) > 300:
                    state.history_log.pop(0)

            # Database logging every 5 seconds
            if frame_count % 150 == 0:
                try:
                    db.log_entry(counts["total_people"], json.dumps(counts["zones"]))
                except Exception as e:
                    print(f"Database logging error: {e}")

            # Status print every 10 seconds
            if frame_count % 300 == 0:
                mode_str = "SIMULATOR" if demo_mode else "CAMERA/VIDEO"
                t_elapsed = (time.time() - t_start) * 1000
                print(f"[STATS] [{mode_str}] Frames: {frame_count} | "
                      f"People: {counts['total_people']} | "
                      f"Anomalies: {len(state.anomaly_feed)} | "
                      f"Tripwire E/X: {tw_totals['entry']}/{tw_totals['exit']} | "
                      f"Frame: {t_elapsed:.0f}ms")

            time.sleep(0.033)

        except Exception as e:
            print(f"[WARNING] Video processing error: {e}")
            import traceback
            traceback.print_exc()
            time.sleep(1)
            continue


def free_port(port=8000):
    try:
        import subprocess
        if sys.platform == "win32":
            cmd = f"Get-NetTCPConnection -LocalPort {port} -ErrorAction SilentlyContinue | ForEach-Object {{ Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }}"
            subprocess.run(["powershell", "-Command", cmd], capture_output=True, timeout=5)
    except Exception:
        pass

def run_server():
    free_port(8000)
    print("=" * 60)
    print("  CROWDALERT ENTERPRISE SERVER v2.0")
    print("=" * 60)
    print("")
    print("  Capabilities:")
    print("  [✓] FastAPI REST + WebSocket API")
    print("  [✓] Multi-Camera Stream Management")
    print("  [✓] YOLOv8 + ByteTrack Detection & Tracking")
    print("  [✓] Real-time Anomaly Detection Engine")
    print("  [✓] Directional Tripwire Entry/Exit Counting")
    print("  [✓] Interactive Canvas Zone Drawing")
    print("  [✓] Prometheus Metrics Monitoring")
    print("  [✓] Live Heatmaps & Zone Analytics")
    print("")
    print("=" * 60)

    # Start video processing in background thread
    video_thread = threading.Thread(target=video_processing_loop, daemon=True)
    video_thread.start()
    print("[SUCCESS] Video processing thread started")

    time.sleep(2)

    print("=" * 60)
    print("[SERVER] Starting Enterprise API server...")
    print("=" * 60)
    print(f"  Dashboard:  http://localhost:8000/static/dashboard.html")
    print(f"  Public:     http://localhost:8000/static/index.html")
    print(f"  API Docs:   http://localhost:8000/docs")
    print(f"  Metrics:    http://localhost:8000/metrics")
    print(f"  Login:      admin / admin123  |  user / user123")
    print("=" * 60)
    print("")

    try:
        uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")
    except KeyboardInterrupt:
        print("\nShutting down CrowdAlert Enterprise...")
        cam.stop_camera()

if __name__ == "__main__":
    run_server()
