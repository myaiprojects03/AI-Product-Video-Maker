"""Start the API on this computer only.

    python backend/scripts/serve.py

Then open http://127.0.0.1:8000/docs to try it in the browser.
"""

import os
import sys
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if __name__ == "__main__":
    # 127.0.0.1 keeps it private: accounts are local and there is no HTTPS, so it must not be reachable from the network.
    uvicorn.run("app.api.main:app", host="127.0.0.1", port=int(os.environ.get("API_PORT", 8000)), log_level="info")
