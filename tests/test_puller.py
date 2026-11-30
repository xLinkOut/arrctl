from __future__ import annotations

from pathlib import Path

import httpx
import respx

from arrctl.config import Document
from arrctl.puller import Puller


@respx.mock
def test_pull_config_and_resource(tmp_path: Path) -> None:
    path = tmp_path / "arr.yaml"
    path.write_text(
        """
version: 1
apps:
  sonarr:
    connection:
      url: http://sonarr
      api_key: test
    # keep me
    config: {}
    resources: {}
"""
    )
    respx.get("http://sonarr/api/v3/system/status").mock(
        return_value=httpx.Response(200, json={"version": "4.0.20"})
    )
    respx.get("http://sonarr/api/v3/config/ui").mock(
        return_value=httpx.Response(
            200,
            json={"id": 1, "firstDayOfWeek": 0, "theme": "dark"},
        )
    )
    respx.get("http://sonarr/api/v3/tag").mock(
        return_value=httpx.Response(200, json=[{"id": 1, "label": "arrctl"}])
    )
    doc = Document.load(path)
    warnings = Puller(doc, only="sonarr.ui,sonarr.tag").pull()
    assert not warnings
    doc.save(path)
    text = path.read_text()
    assert "# keep me" in text
    assert "firstDayOfWeek: 0" in text
    assert "label: arrctl" in text


@respx.mock
def test_pull_omits_secrets(tmp_path: Path) -> None:
    path = tmp_path / "arr.yaml"
    path.write_text(
        """
version: 1
apps:
  sonarr:
    connection:
      url: http://sonarr
      api_key: test
    config: {}
"""
    )
    respx.get("http://sonarr/api/v3/system/status").mock(
        return_value=httpx.Response(200, json={"version": "4.0.20"})
    )
    respx.get("http://sonarr/api/v3/config/host").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": 1,
                "port": 8989,
                "apiKey": "secret",
                "password": "secret",
                "proxyPassword": "",
            },
        )
    )
    doc = Document.load(path)
    Puller(doc, only="sonarr.host").pull()
    doc.save(path)
    text = path.read_text()
    assert "port: 8989" in text
    assert "secret" not in text


@respx.mock
def test_pull_bazarr_omits_secrets(tmp_path: Path) -> None:
    path = tmp_path / "arr.yaml"
    path.write_text(
        """
version: 1
apps:
  bazarr:
    connection:
      url: http://bazarr
      api_key: test
    config: {}
"""
    )
    respx.get("http://bazarr/api/system/status").mock(
        return_value=httpx.Response(200, json={"bazarr_version": "1.6.2"})
    )
    respx.get("http://bazarr/api/system/settings").mock(
        return_value=httpx.Response(
            200,
            json={
                "general": {"theme": "dark", "page_size": 25},
                "auth": {"apikey": "secret", "type": "form"},
                "plex": {"encryption_key": "very-secret"},
                "notifications": {
                    "providers": [
                        {"name": "ntfy", "enabled": True, "url": "ntfy://token@ntfy/topic"}
                    ]
                },
            },
        )
    )
    doc = Document.load(path)
    warnings = Puller(doc).pull()
    doc.save(path)
    text = path.read_text()
    assert "theme: dark" in text
    assert "secret" not in text
    assert "very-secret" not in text
    assert "ntfy://token@" not in text
    assert "notifications:" not in text
    assert any("bazarr.notifications" in warning for warning in warnings)


def test_infer_defaults(tmp_path: Path) -> None:
    path = tmp_path / "arr.yaml"
    path.write_text(
        """
version: 1
apps:
  sonarr:
    connection:
      url: http://sonarr
      api_key: test
    config:
      ui:
        firstDayOfWeek: 1
        theme: dark
  radarr:
    connection:
      url: http://radarr
      api_key: test
    config:
      ui:
        firstDayOfWeek: 1
        theme: light
"""
    )
    doc = Document.load(path)
    Puller(doc, only="sonarr.ui")._infer_defaults()
    assert next(iter(doc.raw)) == "version"
    assert list(doc.raw)[1] == "defaults"
    assert doc.raw["defaults"]["ui"]["firstDayOfWeek"] == 1
    assert "firstDayOfWeek" not in doc.raw["apps"]["sonarr"]["config"]["ui"]
    assert doc.raw["apps"]["sonarr"]["config"]["ui"]["theme"] == "dark"


@respx.mock
def test_pull_keeps_secret_placeholders(tmp_path: Path) -> None:
    path = tmp_path / "arr.yaml"
    path.write_text(
        """
version: 1
apps:
  lidarr:
    connection:
      url: http://lidarr
      api_key: test
    config:
      host:
        port: 8686
        password: ${LIDARR_PASSWORD}
    resources:
      notification:
      - name: ntfy
        implementation: Ntfy
        fields:
          serverUrl: http://ntfy:2586
          accessToken: ${NTFY_TOKEN}
          topics:
          - alerts
"""
    )
    respx.get("http://lidarr/api/v1/system/status").mock(
        return_value=httpx.Response(200, json={"version": "3.1.6"})
    )
    respx.get("http://lidarr/api/v1/config/host").mock(
        return_value=httpx.Response(
            200, json={"id": 1, "port": 8686, "password": "********", "apiKey": "live"}
        )
    )
    respx.get("http://lidarr/api/v1/notification").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": 1,
                    "name": "ntfy",
                    "implementation": "Ntfy",
                    "fields": [
                        {"name": "serverUrl", "value": "http://ntfy:2586"},
                        {"name": "accessToken", "value": "********"},
                        {"name": "topics", "value": ["alerts"]},
                    ],
                },
                {
                    "id": 2,
                    "name": "other",
                    "implementation": "Ntfy",
                    "fields": [{"name": "accessToken", "value": "********"}],
                },
            ],
        )
    )
    doc = Document.load(path)
    Puller(doc, only="lidarr.host,lidarr.notification").pull()
    doc.save(path)
    text = path.read_text()
    assert "password: ${LIDARR_PASSWORD}" in text
    assert "accessToken: ${NTFY_TOKEN}" in text
    assert text.count("accessToken") == 1
    assert "apiKey" not in text
    assert "********" not in text


@respx.mock
def test_pull_keeps_bazarr_secret_placeholders(tmp_path: Path) -> None:
    path = tmp_path / "arr.yaml"
    path.write_text(
        """
version: 1
apps:
  bazarr:
    connection:
      url: http://bazarr
      api_key: test
    config:
      opensubtitlescom:
        username: luca
        password: ${OPENSUBTITLES_PASSWORD}
"""
    )
    respx.get("http://bazarr/api/system/status").mock(
        return_value=httpx.Response(200, json={"bazarr_version": "1.6.2"})
    )
    respx.get("http://bazarr/api/system/settings").mock(
        return_value=httpx.Response(
            200,
            json={"opensubtitlescom": {"username": "luca", "password": "live-secret"}},
        )
    )
    doc = Document.load(path)
    Puller(doc).pull()
    doc.save(path)
    text = path.read_text()
    assert "password: ${OPENSUBTITLES_PASSWORD}" in text
    assert "live-secret" not in text


@respx.mock
def test_pull_skips_last_info_sync(tmp_path: Path) -> None:
    path = tmp_path / "arr.yaml"
    path.write_text(
        """
version: 1
apps:
  radarr:
    connection:
      url: http://radarr
      api_key: test
    resources: {}
"""
    )
    respx.get("http://radarr/api/v3/system/status").mock(
        return_value=httpx.Response(200, json={"version": "7.0.3"})
    )
    respx.get("http://radarr/api/v3/importlist").mock(
        return_value=httpx.Response(
            200,
            json=[{"id": 1, "name": "List", "lastInfoSync": "2026-11-30T09:56:34Z"}],
        )
    )
    doc = Document.load(path)
    Puller(doc, only="radarr.importlist").pull()
    doc.save(path)
    text = path.read_text()
    assert "name: List" in text
    assert "lastInfoSync" not in text
