"""Local record of every intake: one JSONL line per lead, one JSON per call."""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path


class LeadStore:
    def __init__(self, data_dir: str = "data"):
        self.root = Path(data_dir)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "transcripts").mkdir(exist_ok=True)
        self._lock = threading.Lock()

    @property
    def leads_path(self) -> Path:
        return self.root / "leads.jsonl"

    def next_ref(self) -> str:
        with self._lock:
            count = 0
            if self.leads_path.exists():
                with self.leads_path.open() as fh:
                    count = sum(1 for line in fh if line.strip())
            day = datetime.now(timezone.utc).strftime("%y%m%d")
            return f"SL-{day}-{count + 1:04d}"

    def save_lead(self, record: dict) -> str:
        ref = record.get("reference") or self.next_ref()
        record["reference"] = ref
        record.setdefault("created_at", datetime.now(timezone.utc).isoformat())
        with self._lock:
            with self.leads_path.open("a") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return ref

    def save_transcript(self, call_sid: str, record: dict) -> Path:
        safe = "".join(c for c in (call_sid or "unknown") if c.isalnum() or c in "-_") or "unknown"
        path = self.root / "transcripts" / f"{safe}.json"
        with self._lock:
            path.write_text(json.dumps(record, indent=2, ensure_ascii=False))
        return path

    def load_transcript(self, call_sid: str) -> dict | None:
        safe = "".join(c for c in (call_sid or "") if c.isalnum() or c in "-_")
        path = self.root / "transcripts" / f"{safe}.json"
        if not path.exists():
            return None
        return json.loads(path.read_text())
