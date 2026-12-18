"""The proxy serves the built React dashboard at /dashboard."""

from fastapi.testclient import TestClient

from shoji.app import create_app
from shoji.config import Settings


def settings(**overrides):
    return Settings(_env_file=None, groq_api_key="k", **overrides)


def test_serves_a_built_dashboard(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><div id=root></div>")
    (tmp_path / "assets" / "app.js").write_text("console.log('shoji')")
    with TestClient(create_app(settings(shoji_dashboard_dir=tmp_path))) as c:
        page = c.get("/dashboard/")
        asset = c.get("/dashboard/assets/app.js")
        bare = c.get("/dashboard", follow_redirects=False)
        root = c.get("/", follow_redirects=False)
    assert page.status_code == 200 and "id=root" in page.text
    assert asset.status_code == 200 and "javascript" in asset.headers["content-type"]
    assert bare.status_code in (301, 307) and bare.headers["location"].endswith("/dashboard/")
    assert root.status_code == 307 and root.headers["location"] == "/dashboard/"


def test_without_a_build_explains_how_to_make_one(tmp_path):
    with TestClient(create_app(settings(shoji_dashboard_dir=tmp_path / "missing"))) as c:
        resp = c.get("/dashboard/")
        health = c.get("/health")
    assert resp.status_code == 404 and "npm run build" in resp.text
    assert health.status_code == 200
