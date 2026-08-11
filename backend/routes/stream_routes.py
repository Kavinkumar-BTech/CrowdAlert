"""
Stream Management Routes
Multi-camera RTSP/Webcam/File stream CRUD API + tripwire management
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import List, Optional
import sys
import os

backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from auth import auth_service as auth
import state

router = APIRouter(prefix="/streams", tags=["Stream Management"])


class AddCameraRequest(BaseModel):
    name: str
    source: str  # "0", "rtsp://...", or video file path
    location: str = ""


class AddTripwireRequest(BaseModel):
    camera_id: str
    name: str
    pt1: List[int]  # [x, y]
    pt2: List[int]  # [x, y]
    direction_vector: Optional[List[float]] = None


@router.get("/cameras")
def list_cameras(current_user: auth.User = Depends(auth.get_current_user)):
    """List all registered camera streams with their status"""
    from stream_manager import stream_manager
    return {"cameras": stream_manager.get_all_cameras()}


@router.post("/cameras")
def add_camera(req: AddCameraRequest, current_user: auth.User = Depends(auth.require_admin)):
    """Register and start a new camera stream"""
    from stream_manager import stream_manager
    camera = stream_manager.add_camera(req.name, req.source, req.location)
    if camera.start():
        return {"message": f"Camera '{req.name}' started", "camera": camera.get_state()}
    else:
        stream_manager.remove_camera(camera.camera_id)
        raise HTTPException(status_code=400, detail=f"Failed to open source: {req.source}")


@router.delete("/cameras/{camera_id}")
def remove_camera(camera_id: str, current_user: auth.User = Depends(auth.require_admin)):
    """Stop and remove a camera stream"""
    from stream_manager import stream_manager
    if stream_manager.remove_camera(camera_id):
        return {"message": f"Camera {camera_id} removed"}
    raise HTTPException(status_code=404, detail="Camera not found")


@router.get("/cameras/{camera_id}")
def get_camera(camera_id: str, current_user: auth.User = Depends(auth.get_current_user)):
    """Get detailed state of a specific camera"""
    from stream_manager import stream_manager
    cam = stream_manager.get_camera(camera_id)
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found")
    return cam.get_state()


@router.get("/stats")
def get_global_stats(current_user: auth.User = Depends(auth.get_current_user)):
    """Get aggregated statistics across all cameras"""
    return state.get_aggregated_telemetry()


@router.get("/anomalies")
def get_anomaly_feed(current_user: auth.User = Depends(auth.get_current_user)):
    """Get recent anomaly alerts"""
    return {"anomalies": state.anomaly_feed[-50:]}


# === Tripwire Management ===

@router.post("/tripwires")
def add_tripwire(req: AddTripwireRequest, current_user: auth.User = Depends(auth.require_admin)):
    """Add a directional tripwire counting line to a camera"""
    from tripwire import get_manager
    mgr = get_manager(req.camera_id)
    line = mgr.add_line(req.name, req.pt1, req.pt2, req.direction_vector)
    return {"message": f"Tripwire '{req.name}' added", "line": line.get_stats()}


@router.get("/tripwires/{camera_id}")
def get_tripwires(camera_id: str, current_user: auth.User = Depends(auth.get_current_user)):
    """Get all tripwire lines and counts for a camera"""
    from tripwire import get_manager
    mgr = get_manager(camera_id)
    return {"tripwires": mgr.get_all_stats(), "totals": mgr.get_totals()}


@router.delete("/tripwires/{camera_id}/{line_id}")
def remove_tripwire(camera_id: str, line_id: str, current_user: auth.User = Depends(auth.require_admin)):
    """Remove a tripwire line"""
    from tripwire import get_manager
    mgr = get_manager(camera_id)
    if mgr.remove_line(line_id):
        return {"message": f"Tripwire {line_id} removed"}
    raise HTTPException(status_code=404, detail="Tripwire not found")
