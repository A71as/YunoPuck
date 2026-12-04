"""
The landing zone ("lake"): immutable raw files under deterministic keys.

Backed by fsspec, so the same code writes to a local folder (``lake/``) or to
S3 / MinIO (``s3://bucket/raw``) by changing the URL. Keys follow the S3
layout ``source/entity/partition=value/...`` so re-runs overwrite the same
object instead of creating duplicates.
"""
import hashlib
import json
import os
import uuid
from typing import Any, List

import fsspec


def s3_storage_options(url: str) -> dict:
    """fsspec options for an s3:// lake. Credentials come from the standard AWS chain (env vars, ~/.aws,
    instance role); YUNOPUCK_S3_ENDPOINT points at MinIO or a local mock instead of AWS. The region is passed on
    because botocore reads only AWS_DEFAULT_REGION: signed for the wrong Region, the redirected request fails."""
    if not url.startswith("s3://"):
        return {}
    client_kwargs = {}
    if os.getenv("YUNOPUCK_S3_ENDPOINT"):
        client_kwargs["endpoint_url"] = os.environ["YUNOPUCK_S3_ENDPOINT"]
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    if region:
        client_kwargs["region_name"] = region
    return {"client_kwargs": client_kwargs} if client_kwargs else {}


class Lake:
    def __init__(self, url: str, **storage_options):
        self.url = url.rstrip("/")
        storage_options = {**s3_storage_options(self.url), **storage_options}
        self.fs, self.root = fsspec.core.url_to_fs(self.url, **storage_options)
        self.root = self.root.rstrip("/")
        self.is_local = "file" in (self.fs.protocol if isinstance(self.fs.protocol, tuple) else (self.fs.protocol,))

    # ---- keys -------------------------------------------------------------

    @staticmethod
    def play_by_play_key(season: str, game_id: int) -> str:
        return f"nhl/play_by_play/season={season}/game_id={game_id}.json"

    # Snapshots: re-landing the same season/date/team overwrites the same object.
    @staticmethod
    def standings_key(season: str, day) -> str:
        return f"nhl/standings/season={season}/date={day.isoformat()}.json"

    @staticmethod
    def roster_key(season: str, team: str) -> str:
        return f"nhl/roster/season={season}/team={team}.json"

    @staticmethod
    def schedule_key(season: str, team: str) -> str:
        return f"nhl/schedule/season={season}/team={team}.json"

    # NHL stats API team season totals: re-landed daily, overwriting the same object.
    @staticmethod
    def team_summary_key(season: str) -> str:
        return f"nhl/team_summary/season={season}/team_summary.json"

    # MoneyPuck files a season under its start year (shots_2025.zip is 2025-26); stored exactly as downloaded.
    @staticmethod
    def moneypuck_shots_key(season: str) -> str:
        return f"moneypuck/shots/season={season}/shots_{str(season)[:4]}.zip"

    @staticmethod
    def moneypuck_teams_key(season: str) -> str:
        return f"moneypuck/teams/season={season}/teams.csv"

    @staticmethod
    def moneypuck_skaters_key(season: str) -> str:
        return f"moneypuck/skaters/season={season}/skaters.csv"

    @staticmethod
    def moneypuck_goalies_key(season: str) -> str:
        return f"moneypuck/goalies/season={season}/goalies.csv"

    @staticmethod
    def moneypuck_lines_key(season: str) -> str:
        return f"moneypuck/lines/season={season}/lines.csv"

    def _path(self, key: str) -> str:
        return f"{self.root}/{key}"

    def uri(self, key: str) -> str:
        """Location a reader such as DuckDB can open directly."""
        if self.is_local:
            return os.path.abspath(self._path(key)).replace("\\", "/")
        return self.fs.unstrip_protocol(self._path(key))

    # ---- read / write -----------------------------------------------------

    def exists(self, key: str) -> bool:
        return self.fs.exists(self._path(key))

    def put_bytes(self, key: str, data: bytes) -> None:
        """Write an object. Locally: temp file + atomic rename, so a crash never leaves a
        truncated file under the real key. S3 PUTs are already all-or-nothing."""
        path = self._path(key)
        if not self.is_local:
            self.fs.pipe_file(path, data)
            return
        self.fs.makedirs(path.rsplit("/", 1)[0], exist_ok=True)
        tmp = f"{path}.tmp-{uuid.uuid4().hex}"
        try:
            self.fs.pipe_file(tmp, data)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    def put_json(self, key: str, obj: Any) -> None:
        self.put_bytes(key, json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    def get_text(self, key: str) -> str:
        return self.fs.cat_file(self._path(key)).decode("utf-8")

    def get_json(self, key: str) -> Any:
        return json.loads(self.get_text(key))

    def append_lines(self, key: str, lines: List[str]) -> None:
        """Append text lines (object stores have no append, so read + rewrite)."""
        if not lines:
            return
        existing = self.get_text(key) if self.exists(key) else ""
        self.put_bytes(key, (existing + "".join(line + "\n" for line in lines)).encode("utf-8"))

    def list(self, prefix: str) -> List[str]:
        """Keys under a prefix, sorted. Journal files (``_journal/``) are only listed when asked for."""
        base = self._path(prefix)
        if not self.fs.exists(base):
            return []
        found = self.fs.find(base) if self.fs.isdir(base) else [base]
        root = self.root + "/"
        # skip other writers' in-flight temp files (see put_bytes)
        return sorted(p.replace("\\", "/").split(root, 1)[-1] for p in found if ".tmp-" not in p.rsplit("/", 1)[-1])

    def fingerprint(self, key: str) -> str:
        """Content identity used for idempotent loads: the S3 ETag, or an MD5 for local files."""
        info = self.fs.info(self._path(key))
        etag = info.get("ETag") or info.get("etag")
        if etag:
            return str(etag).strip('"')
        return hashlib.md5(self.fs.cat_file(self._path(key))).hexdigest()
