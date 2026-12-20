from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    mode: str  # "live" or "mock"
    host: str
    port: int
    data_dir: Path
    policies_dir: Path
    ui_dir: Path
    var_dir: Path
    db_path: Path
    audit_jsonl_path: Path
    ttl_seconds: int
    sandbox_host_url: str


def load_settings() -> Settings:
    raw_mode = (
        os.environ.get("TKC_MODE")
        or os.environ.get("OPENSHELL_MODE")
        or "mock"
    ).strip().lower()
    mode = "live" if raw_mode in {"live", "real"} else "mock"

    var_dir = Path(os.environ.get("TKC_VAR_DIR", str(ROOT_DIR / "var")))
    var_dir.mkdir(parents=True, exist_ok=True)
    (var_dir / "demo_logs").mkdir(parents=True, exist_ok=True)

    port = int(os.environ.get("TKC_PORT", "8787"))
    sandbox_host_url = os.environ.get(
        "TKC_SANDBOX_HOST_URL",
        f"http://host.openshell.internal:{port}" if mode == "live" else f"http://127.0.0.1:{port}",
    )

    return Settings(
        mode=mode,
        host=os.environ.get("TKC_HOST", "0.0.0.0"),
        port=port,
        data_dir=Path(os.environ.get("TKC_DATA_DIR", str(ROOT_DIR / "data" / "north_star_roast"))),
        policies_dir=Path(os.environ.get("TKC_POLICIES_DIR", str(ROOT_DIR / "policies"))),
        ui_dir=Path(os.environ.get("TKC_UI_DIR", str(ROOT_DIR / "ui"))),
        var_dir=var_dir,
        db_path=var_dir / "tkc.db",
        audit_jsonl_path=var_dir / "audit.jsonl",
        ttl_seconds=int(os.environ.get("TKC_TTL_SECONDS", "60")),
        sandbox_host_url=sandbox_host_url,
    )
