from ultralytics import YOLO
import supervision as sv
import os

# Get the correct path to the model
model_path = os.path.join(os.path.dirname(__file__), "..", "models", "ai_models", "yolov8s.pt")
model = YOLO(model_path)
tracker = sv.ByteTrack()

def track_people(frame):
    # Only detect person (class 0) at the YOLO inference level
    results = model(frame, imgsz=640, conf=0.4, classes=[0], verbose=False)[0]
    det = sv.Detections.from_ultralytics(results)
    
    # Filter class_id 0 just to be absolutely sure
    if det.class_id is not None:
        det = det[det.class_id == 0]

    tracked = tracker.update_with_detections(det)

    # Safe check if tracker_id is None or empty
    if tracked.tracker_id is None or len(tracked.tracker_id) == 0:
        return []

    people = []
    for xyxy, tid in zip(tracked.xyxy, tracked.tracker_id):
        x1, y1, x2, y2 = map(int, xyxy)
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        people.append({
            "id": int(tid),
            "bbox": (x1, y1, x2, y2),
            "centroid": (cx, cy)
        })
    return people