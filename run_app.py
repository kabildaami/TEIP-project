"""Start the TEIP integrated FastAPI app: python run_app.py"""

import argparse

import uvicorn

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--reload", action="store_true")
    a = p.parse_args()
    print(f"TEIP dashboard: http://{a.host}:{a.port}")
    uvicorn.run("backend.app:app", host=a.host, port=a.port, reload=a.reload)
