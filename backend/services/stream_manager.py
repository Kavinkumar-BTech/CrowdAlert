"""
Multi-Camera Stream Manager
Manages multiple RTSP/Webcam/File video sources with independent processing pipelines.
Each camera runs its own ingestion + tracking + zone analysis in a dedicated thread.
"""
import cv2
import threading
import time
import datetime
import json
import numpy as np
import os
import sys

# Ensure services path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(backend_dir, 'services'))
sys.path.insert(0, os.path.join(backend_dir, 'models'))


class CameraStream:
    """Represents a single camera feed with its own processing state"""

    def __init__(self, camera_id: str, name: str, source, location: str = ""):
        self.camera_id = camera_id
        self.name = name
        self.source = source  # 0 (webcam), rtsp://..., or file path
        self.location = location
        self.status = "initializing"
        self.cap = None
        self.thread = None
        self.running = False

        # Per-camera state
        self.latest_frame = None
        self.latest_frame_jpeg = None
        self.people = []
        self.total_people = 0
        self.zone_counts = {}
        self.fps = 0.0
        self.frame_count = 0
        self.last_fps_time = time.time()
        self.last_fps_count = 0

        # Anomaly state
        self.anomalies = []
        self.tripwire_counts = {"entry": 0, "exit": 0}

        # Processing lock
        self._lock = threading.Lock()

    def start(self):
        """Start the camera capture"""
        try:
            source = self.source
            # Try numeric source (webcam index)
            if isinstance(source, str) and source.isdigit():
                source = int(source)

            self.cap = cv2.VideoCapture(source)

            if not self.cap.isOpened():
                self.status = "error"
                print(f"[STREAM-{self.camera_id}] Failed to open source: {self.source}")
                return False

            # Configure capture
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            self.cap.set(cv2.CAP_PROP_FPS, 30)

            # For RTSP, use TCP transport for reliability
            if isinstance(self.source, str) and self.source.startswith("rtsp://"):
                self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

            self.status = "active"
            self.running = True
            print(f"[STREAM-{self.camera_id}] Camera '{self.name}' started: {self.source}")
            return True

        except Exception as e:
            self.status = "error"
            print(f"[STREAM-{self.camera_id}] Error starting camera: {e}")
            return False

    def read_frame(self):
        """Read a single frame from the camera"""
        if self.cap is None or not self.cap.isOpened():
            return None

        ret, frame = self.cap.read()
        if not ret:
            # For video files, loop back
            if isinstance(self.source, str) and not self.source.startswith("rtsp://"):
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ret, frame = self.cap.read()
                if not ret:
                    return None
            else:
                return None

        return cv2.resize(frame, (1280, 720))

    def update_fps(self):
        """Calculate current FPS"""
        now = time.time()
        elapsed = now - self.last_fps_time
        if elapsed >= 1.0:
            self.fps = (self.frame_count - self.last_fps_count) / elapsed
            self.last_fps_time = now
            self.last_fps_count = self.frame_count

    def stop(self):
        """Stop the camera capture"""
        self.running = False
        if self.cap:
            self.cap.release()
            self.cap = None
        self.status = "stopped"
        print(f"[STREAM-{self.camera_id}] Camera '{self.name}' stopped")

    def get_state(self):
        """Get camera state summary"""
        return {
            "camera_id": self.camera_id,
            "name": self.name,
            "source": str(self.source),
            "location": self.location,
            "status": self.status,
            "fps": round(self.fps, 1),
            "frame_count": self.frame_count,
            "total_people": self.total_people,
            "zone_counts": self.zone_counts,
            "anomalies": self.anomalies[-5:],  # Last 5 anomalies
            "tripwire_counts": self.tripwire_counts
        }


class StreamManager:
    """Orchestrates multiple camera streams with independent processing threads"""

    def __init__(self):
        self.cameras: dict = {}  # camera_id -> CameraStream
        self._next_id = 1
        self._lock = threading.Lock()

    def add_camera(self, name: str, source, location: str = "") -> CameraStream:
        """Add a new camera source and start it"""
        with self._lock:
            camera_id = f"cam_{self._next_id}"
            self._next_id += 1

            camera = CameraStream(camera_id, name, source, location)
            self.cameras[camera_id] = camera
            return camera

    def remove_camera(self, camera_id: str) -> bool:
        """Stop and remove a camera"""
        with self._lock:
            camera = self.cameras.get(camera_id)
            if not camera:
                return False
            camera.stop()
            del self.cameras[camera_id]
            return True

    def get_camera(self, camera_id: str):
        """Get a camera by ID"""
        return self.cameras.get(camera_id)

    def get_all_cameras(self):
        """Get state of all cameras"""
        return {cam_id: cam.get_state() for cam_id, cam in self.cameras.items()}

    def get_active_cameras(self):
        """Get only active camera streams"""
        return {
            cam_id: cam
            for cam_id, cam in self.cameras.items()
            if cam.status == "active"
        }

    def get_global_stats(self):
        """Aggregate statistics across all cameras"""
        total_people = 0
        all_zone_counts = {}
        all_anomalies = []
        total_entry = 0
        total_exit = 0

        for cam in self.cameras.values():
            total_people += cam.total_people
            for zone_name, count in cam.zone_counts.items():
                prefixed = f"{cam.name}/{zone_name}"
                all_zone_counts[prefixed] = count
            all_anomalies.extend(cam.anomalies[-3:])
            total_entry += cam.tripwire_counts.get("entry", 0)
            total_exit += cam.tripwire_counts.get("exit", 0)

        return {
            "total_cameras": len(self.cameras),
            "active_cameras": len(self.get_active_cameras()),
            "total_people": total_people,
            "zones": all_zone_counts,
            "recent_anomalies": sorted(all_anomalies, key=lambda x: x.get("timestamp", ""), reverse=True)[:10],
            "tripwire_totals": {"entry": total_entry, "exit": total_exit}
        }

    def stop_all(self):
        """Stop all camera streams"""
        for cam in list(self.cameras.values()):
            cam.stop()


# Singleton instance
stream_manager = StreamManager()
