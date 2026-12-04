"""fsspec options for an S3 lake (D25). botocore reads AWS_DEFAULT_REGION, not AWS_REGION, so without passing the
region s3fs signs for us-east-1, S3 redirects to the bucket's Region, and the redirected request fails with
"No AWSAccessKey was presented" (seen against the real us-east-2 bucket on 2026-12-03)."""
from yunopuck.lake import s3_storage_options


def _clear(monkeypatch):
    for name in ("YUNOPUCK_S3_ENDPOINT", "AWS_REGION", "AWS_DEFAULT_REGION"):
        monkeypatch.delenv(name, raising=False)


def test_the_lake_region_reaches_s3fs(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("AWS_REGION", "us-east-2")
    assert s3_storage_options("s3://bucket/lake") == {"client_kwargs": {"region_name": "us-east-2"}}


def test_aws_default_region_also_counts(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-2")
    assert s3_storage_options("s3://bucket/lake")["client_kwargs"]["region_name"] == "us-east-2"


def test_an_endpoint_and_a_region_go_together(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("YUNOPUCK_S3_ENDPOINT", "http://localhost:9000")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    assert s3_storage_options("s3://bucket/lake") == {
        "client_kwargs": {"endpoint_url": "http://localhost:9000", "region_name": "us-east-1"}}


def test_nothing_is_set_for_a_local_lake_or_without_settings(monkeypatch):
    _clear(monkeypatch)
    assert s3_storage_options("s3://bucket/lake") == {}
    monkeypatch.setenv("AWS_REGION", "us-east-2")
    assert s3_storage_options("lake") == {}
