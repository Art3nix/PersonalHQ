"""The pages search engines see."""

import json
import re

import pytest


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.mark.parametrize("path", ["/", "/privacy", "/terms"])
def test_public_page_describes_itself(client, path):
    html = client.get(path).get_data(as_text=True)
    assert html.count("<h1") == 1
    assert 10 < len(re.search(r"<title>(.*?)</title>", html).group(1)) <= 70
    assert 70 < len(re.search(r'name="description" content="(.*?)"', html).group(1)) <= 165
    assert f'<link rel="canonical" href="https://meetkairos.app{path}">' in html
    assert "noindex" not in html
    # Nothing is loaded from another site before a visitor agrees to it
    assert not re.search(r'<(script|link|img)[^>]+(src|href)="https?://(?!meetkairos\.app)', html)


def test_landing_structured_data_is_valid(client):
    html = client.get("/").get_data(as_text=True)
    data = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1))
    assert [node["@type"] for node in data["@graph"]] == ["Organization", "WebSite", "WebApplication"]


def test_images_shared_with_other_sites_exist(client):
    html = client.get("/").get_data(as_text=True)
    for path in set(re.findall(r"https://meetkairos\.app(/static/[^\"]+)", html)):
        assert client.get(path).status_code == 200, path


def test_app_pages_stay_out_of_search(client):
    assert "noindex" in client.get("/auth/login").get_data(as_text=True)


@pytest.mark.parametrize("path", ["/robots.txt", "/sitemap.xml", "/llms.txt", "/ai.txt"])
def test_crawler_files_are_served_from_the_root(client, path):
    assert client.get(path).status_code == 200
