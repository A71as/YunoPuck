"""The lake on S3: landing and warehouse loads against a local S3 mock (moto server), no AWS account needed.

Same code path as production S3 or MinIO, with YUNOPUCK_S3_ENDPOINT pointing at the mock.
"""
import pytest

from conftest import FakeNHL, pbp_for

pytest.importorskip("s3fs")
moto_server = pytest.importorskip("moto.server")

BUCKET = "yunopuck-test"
SEASON = "20242025"
IDS = [2024020001, 2024020002]


@pytest.fixture
def s3(monkeypatch):
    import boto3
    server = moto_server.ThreadedMotoServer(ip_address="127.0.0.1", port=0, verbose=False)
    server.start()
    host, port = server.get_host_and_port()
    endpoint = f"http://{host}:{port}"
    import requests
    requests.post(f"{endpoint}/moto-api/reset", timeout=10)   # moto keeps state per process: start empty
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("YUNOPUCK_S3_ENDPOINT", endpoint)
    boto3.client("s3", endpoint_url=endpoint, region_name="us-east-1").create_bucket(Bucket=BUCKET)
    yield endpoint
    server.stop()


@pytest.fixture
def s3_lake(s3):
    from yunopuck.lake import Lake
    return Lake(f"s3://{BUCKET}/raw")


def test_lake_round_trip_on_s3(s3_lake):
    key = s3_lake.play_by_play_key(SEASON, IDS[0])
    s3_lake.put_json(key, pbp_for(IDS[0], season=20242025))

    assert s3_lake.exists(key)
    assert s3_lake.list("nhl/play_by_play/") == [key]
    assert s3_lake.get_json(key)["id"] == IDS[0]
    assert s3_lake.uri(key) == f"s3://{BUCKET}/raw/{key}"
    assert len(s3_lake.fingerprint(key)) == 32   # the S3 ETag (MD5 for a single-part upload)


def test_land_then_load_the_warehouse_from_s3(s3_lake, tmp_path):
    from yunopuck.ingest import backfill_season
    from yunopuck.nhl import NHLClient
    from yunopuck.warehouse import Warehouse
    client = NHLClient(fetch=FakeNHL({i: pbp_for(i, season=20242025) for i in IDS}), min_interval=0)

    stats = backfill_season(client, s3_lake, SEASON, stop_after_missing=1)
    assert stats["landed"] == 2

    wh = Warehouse(str(tmp_path / "wh.duckdb"), s3_lake)
    wh.setup()
    assert wh.load_play_by_play() == {"loaded": 2, "skipped": 0}       # DuckDB read the objects over httpfs
    assert wh.load_play_by_play() == {"loaded": 0, "skipped": 2}       # ETags unchanged: nothing reloaded
    assert [r[0] for r in wh.query("select game_id from raw.play_by_play order by 1")] == IDS
    assert wh.query("select min(source_key) from raw.play_by_play")[0][0].startswith("nhl/play_by_play/")
    wh.close()
