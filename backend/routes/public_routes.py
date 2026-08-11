"""
Public Routes
Public endpoints that don't require authentication
"""

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import state

router = APIRouter(tags=["Public"])

@router.get("/")
def root():
    """Root endpoint"""
    return {
        "message": "CrowdAlert API",
        "version": "1.0",
        "status": "operational"
    }

@router.get("/health")
def health_check():
    """Health check endpoint"""
    return {"status": "healthy", "service": "CrowdAlert API"}

@router.get("/count")
@router.get("/get_count")
def get_count():
    """
    Get current people count
    Public endpoint - no authentication required
    """
    import database as db
    thresholds = db.get_all_thresholds()
    response_data = state.live_count.copy()
    response_data["thresholds"] = thresholds
    return response_data

@router.get("/video_feed")
def video_feed():
    """
    Video stream endpoint
    Returns MJPEG stream
    """
    import cv2
    import time
    import numpy as np
    
    def generate():
        while True:
            if state.latest_frame is not None:
                try:
                    _, buffer = cv2.imencode('.jpg', state.latest_frame)
                    frame_bytes = buffer.tobytes()
                    yield (b'--frame\r\n'
                           b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')
                except Exception as e:
                    print(f"Video feed error: {e}")
                    break
            else:
                # Send a placeholder if no frame yet
                placeholder = np.zeros((480, 854, 3), dtype=np.uint8)
                cv2.putText(placeholder, "Waiting for CrowdAlert Video Feed...", (150, 240),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
                _, buffer = cv2.imencode('.jpg', placeholder)
                frame_bytes = buffer.tobytes()
                yield (b'--frame\r\n'
                       b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')
            time.sleep(0.05)
    
    return StreamingResponse(
        generate(),
        media_type="multipart/x-mixed-replace; boundary=frame"
    )

