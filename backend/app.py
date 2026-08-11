"""
CrowdAlert Enterprise Application Server
Mounts all modular routers, WebSocket telemetry, zone drawing API, and multi-camera management
"""

from fastapi import FastAPI, Depends, HTTPException, status, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from pydantic import BaseModel
from typing import List, Optional
import asyncio
import json
import os
import sys
import time

# Setup paths
backend_dir = os.path.dirname(os.path.abspath(__file__))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)
    sys.path.insert(0, os.path.join(backend_dir, 'services'))
    sys.path.insert(0, os.path.join(backend_dir, 'models'))
    sys.path.insert(0, os.path.join(backend_dir, 'auth'))

from routes.auth_routes import router as auth_router
from routes.admin_routes import router as admin_router
from routes.analytics_routes import router as analytics_router
from routes.public_routes import router as public_router
from routes.stream_routes import router as stream_router

import state
from auth import auth_service as auth
from ws_manager import manager as ws_manager

app = FastAPI(title="CrowdAlert Enterprise API", version="2.0",
              description="Enterprise Real-Time Spatial Intelligence & Crowd Management")

# CORS Configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include modular routes
app.include_router(public_router)
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(analytics_router)
app.include_router(stream_router)

# ==================== Compatibility Endpoints ====================

@app.post("/login", response_model=auth.Token)
def compatibility_login(login_data: auth.LoginRequest):
    user = auth.authenticate_user(login_data.username, login_data.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    access_token = auth.create_access_token(
        data={"sub": user["username"], "role": user["role"]}
    )
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "role": user["role"],
        "username": user["username"]
    }

@app.get("/get_count")
def compatibility_get_count():
    import database as db
    thresholds = db.get_all_thresholds()
    response_data = state.get_aggregated_telemetry()
    response_data["thresholds"] = thresholds
    return response_data

@app.get("/video_feed")
def compatibility_video_feed():
    from routes.public_routes import video_feed
    return video_feed()

@app.get("/export_csv")
def compatibility_export_csv(current_user: auth.User = Depends(auth.require_admin)):
    from routes.analytics_routes import export_csv
    return export_csv(current_user)

@app.get("/export_pdf")
def compatibility_export_pdf(current_user: auth.User = Depends(auth.require_admin)):
    from routes.analytics_routes import export_pdf
    return export_pdf(current_user)

@app.get("/thresholds")
def compatibility_get_thresholds(current_user: auth.User = Depends(auth.get_current_user)):
    import database as db
    return db.get_all_thresholds()

@app.post("/set_threshold")
def compatibility_set_threshold(zone_name: str, max_capacity: int,
                                current_user: auth.User = Depends(auth.require_admin)):
    import database as db
    db.set_threshold(zone_name, max_capacity)
    return {"message": f"Threshold for {zone_name} set to {max_capacity}"}

# ==================== Enterprise WebSocket Telemetry ====================

@app.websocket("/ws/telemetry")
async def websocket_telemetry(websocket: WebSocket):
    """Real-time telemetry stream with sub-50ms target latency"""
    await ws_manager.connect(websocket)
    state.metrics["ws_connections"] = ws_manager.connection_count
    import database as db
    try:
        while True:
            thresholds = db.get_all_thresholds()
            payload = state.get_aggregated_telemetry()
            payload["thresholds"] = thresholds
            payload["type"] = "telemetry"
            await websocket.send_json(payload)
            await asyncio.sleep(0.3)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        ws_manager.disconnect(websocket)
        state.metrics["ws_connections"] = ws_manager.connection_count

@app.websocket("/ws/video/{camera_id}")
async def websocket_video_feed(websocket: WebSocket, camera_id: str):
    """Binary JPEG video frame stream for a specific camera"""
    await ws_manager.connect(websocket)
    ws_manager.subscribe_camera(websocket, camera_id)
    try:
        while True:
            # Get frame from camera state
            cam_state = state.camera_states.get(camera_id)
            if cam_state and cam_state.get("frame") is not None:
                import cv2
                _, buffer = cv2.imencode('.jpg', cam_state["frame"], [cv2.IMWRITE_JPEG_QUALITY, 70])
                await websocket.send_bytes(buffer.tobytes())
            await asyncio.sleep(0.05)  # ~20 FPS
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        ws_manager.disconnect(websocket)

# ==================== Zone Drawing API (Canvas Integration) ====================

class ZoneDrawRequest(BaseModel):
    name: str
    points: List[List[int]]
    camera_id: Optional[str] = None

@app.post("/api/zones/draw")
def draw_zone(req: ZoneDrawRequest, current_user: auth.User = Depends(auth.require_admin)):
    """Save a zone drawn on the interactive canvas overlay"""
    import zones as zn
    zn.add_zone(req.name, req.points)
    zn.save_zones()
    return {"message": f"Zone '{req.name}' created", "zones": zn.zones}

@app.get("/api/zones")
def get_zones():
    """Get all zones for canvas rendering"""
    import zones as zn
    return {"zones": zn.zones}

@app.put("/api/zones/{zone_id}")
def update_zone_points(zone_id: int, req: ZoneDrawRequest,
                       current_user: auth.User = Depends(auth.require_admin)):
    """Update zone polygon points from canvas drag"""
    import zones as zn
    zn.update_zone(zone_id, req.points)
    if req.name:
        for z in zn.zones:
            if z["id"] == zone_id:
                z["name"] = req.name
                break
    zn.save_zones()
    return {"message": f"Zone {zone_id} updated", "zones": zn.zones}

@app.delete("/api/zones/{zone_id}")
def delete_zone(zone_id: int, current_user: auth.User = Depends(auth.require_admin)):
    """Delete a zone"""
    import zones as zn
    zn.delete_zone_by_id(zone_id)
    zn.save_zones()
    return {"message": f"Zone {zone_id} deleted"}

# ==================== Prometheus-Compatible Metrics ====================

@app.get("/metrics")
def prometheus_metrics():
    """Expose Prometheus-compatible metrics for monitoring"""
    uptime = time.time() - state.metrics["uptime_start"]
    lines = []
    lines.append(f'# HELP crowdalert_uptime_seconds Server uptime in seconds')
    lines.append(f'# TYPE crowdalert_uptime_seconds gauge')
    lines.append(f'crowdalert_uptime_seconds {uptime:.1f}')
    lines.append(f'# HELP crowdalert_total_people Current total detected people')
    lines.append(f'# TYPE crowdalert_total_people gauge')
    lines.append(f'crowdalert_total_people {state.live_count.get("total_people", 0)}')
    lines.append(f'# HELP crowdalert_ws_connections Active WebSocket connections')
    lines.append(f'# TYPE crowdalert_ws_connections gauge')
    lines.append(f'crowdalert_ws_connections {ws_manager.connection_count}')
    lines.append(f'# HELP crowdalert_frames_processed Total frames processed')
    lines.append(f'# TYPE crowdalert_frames_processed counter')
    lines.append(f'crowdalert_frames_processed {state.metrics.get("total_frames_processed", 0)}')
    lines.append(f'# HELP crowdalert_active_cameras Number of active cameras')
    lines.append(f'# TYPE crowdalert_active_cameras gauge')
    lines.append(f'crowdalert_active_cameras {len(state.camera_states)}')

    for cam_id, cs in state.camera_states.items():
        fps = cs.get("fps", 0)
        lines.append(f'crowdalert_camera_fps{{camera_id="{cam_id}"}} {fps:.1f}')

    return "\n".join(lines) + "\n"

# ==================== Serve Frontend ====================

project_root = os.path.dirname(backend_dir)
frontend_path = os.path.join(project_root, "frontend")
if os.path.exists(frontend_path):
    app.mount("/static", StaticFiles(directory=frontend_path), name="static")
    print(f"[SUCCESS] Frontend static files mounted at /static")
else:
    print(f"[ERROR] Frontend directory not found at: {frontend_path}")
