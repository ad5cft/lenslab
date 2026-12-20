"""Run the LensLab API with uvicorn: ``python -m lenslab_api`` or ``lenslab-api``."""

from __future__ import annotations

import os


def main() -> None:
    import uvicorn

    host = os.environ.get("LENSLAB_HOST", "0.0.0.0")
    port = int(os.environ.get("LENSLAB_PORT", "8000"))
    uvicorn.run("lenslab_api.app:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
