from app.db import connection_help


def test_direct_supabase_url_names_the_fix_without_leaking_credentials():
    text = connection_help("postgresql://postgres:s3cretpw@db.abc.supabase.co:5432/postgres", OSError(101, "unreachable"))
    assert "Session pooler" in text and "IPv6-only" in text
    assert "s3cretpw" not in text


def test_other_unreachable_host_points_at_host_and_port():
    text = connection_help("postgresql://u:s3cretpw@db.example.com:5432/x", TimeoutError())
    assert "Check the host and port" in text and "s3cretpw" not in text
