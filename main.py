"""
CrowdAlert - Root Entry Point Launcher
"""
import os
import sys

# Change working directory to backend and append to path
root_dir = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.join(root_dir, "backend")

if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

os.chdir(backend_dir)

if __name__ == "__main__":
    import unified_server
    unified_server.run_server()
