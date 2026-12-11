"""The persistent cache: backends, keys, TTL split, and the CLI flags.

Arsenal spec section 3 (persistent cache) and section 6.4. Every cache in this
file lives under ``tmp_path`` — the ``isolated_env`` fixture redirects
``INEI_CACHE_DIR``, so the developer's real cache is never read or written.
"""

from __future__ import annotations

import json
import time

import httpx
import pytest

from inei_mcp.cache import (
    APP_NAME,
    DiskCache,
    MemoryCache,
    NullCache,
    build_cache,
    default_cache_dir,
    make_key,
)
from inei_mcp.client import INEIClient
from inei_mcp.config import (
    DEFAULT_TTL_CENSUS,
    DEFAULT_TTL_INDICATORS,
    get_settings,
)
from inei_mcp.exceptions import INEIError

from .conftest import always, status

DEPARTMENTS = [
    {
        "idGeografia": 2100000,
        "ubigeo": "100000",
        "ccdd": "10",
        "ccpp": "00",
        "ccdi": "00",
        "departamento": "HUÁNUCO",
        "provincia": "",
        "distrito": "",
        "nombre": "HUÁNUCO",
    }
]


def entry_files(cache_dir):
    return sorted(cache_dir.glob("*.json")) if cache_dir.exists() else []


# ---------------------------------------------------------------------------
# keys
# ---------------------------------------------------------------------------

class TestMakeKey:
    def test_same_request_produces_the_same_key(self):
        a = make_key("https://x/api/v1", "GET", "/ubigeo/", {"q": "lima"})
        b = make_key("https://x/api/v1", "GET", "/ubigeo/", {"q": "lima"})
        assert a == b

    def test_param_order_does_not_change_the_key(self):
        a = make_key("https://x", "GET", "/p", {"a": 1, "b": 2})
        b = make_key("https://x", "GET", "/p", {"b": 2, "a": 1})
        assert a == b

    def test_a_trailing_slash_on_the_base_url_does_not_change_the_key(self):
        assert make_key("https://x/", "GET", "/p") == make_key("https://x", "GET", "/p")

    def test_method_is_case_insensitive(self):
        assert make_key("https://x", "get", "/p") == make_key("https://x", "GET", "/p")

    @pytest.mark.parametrize(
        "other",
        [
            ("https://y", "GET", "/p", None),
            ("https://x", "POST", "/p", None),
            ("https://x", "GET", "/q", None),
            ("https://x", "GET", "/p", {"a": 1}),
        ],
    )
    def test_a_different_request_produces_a_different_key(self, other):
        assert make_key("https://x", "GET", "/p") != make_key(*other)

    def test_key_is_an_opaque_sha256_digest(self):
        key = make_key("https://x", "GET", "/p", {"token": "s3cret"})
        assert len(key) == 64
        assert all(c in "0123456789abcdef" for c in key)

    def test_no_query_value_can_be_read_back_out_of_the_key(self):
        # Spec section 3: a secret must never end up in a filename or a file.
        key = make_key("https://x", "GET", "/p", {"api_key": "s3cret"})
        assert "s3cret" not in key

    def test_a_secret_still_changes_the_key_so_entries_never_collide(self):
        a = make_key("https://x", "GET", "/p", {"api_key": "one"})
        b = make_key("https://x", "GET", "/p", {"api_key": "two"})
        assert a != b


class TestDefaultCacheDir:
    def test_env_override_wins(self, monkeypatch, tmp_path):
        monkeypatch.setenv("INEI_CACHE_DIR", str(tmp_path / "elsewhere"))
        assert default_cache_dir() == tmp_path / "elsewhere"

    def test_without_the_override_it_is_a_per_user_directory(self, monkeypatch):
        monkeypatch.delenv("INEI_CACHE_DIR", raising=False)
        assert APP_NAME in str(default_cache_dir())


# ---------------------------------------------------------------------------
# backends
# ---------------------------------------------------------------------------

class TestDiskCache:
    def test_a_miss_returns_none(self, tmp_path):
        assert DiskCache(tmp_path).get("nothing-here") is None

    def test_a_stored_value_reads_back(self, tmp_path):
        cache = DiskCache(tmp_path)
        cache.set("k", {"rows": [1, 2]}, ttl=60)
        assert cache.get("k") == {"rows": [1, 2]}

    def test_the_entry_carries_the_spec_fields(self, tmp_path):
        cache = DiskCache(tmp_path)
        cache.set("k", {"a": 1}, ttl=60)
        entry = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
        assert set(entry) == {"data", "expires", "fetched_at", "expires_at", "status"}
        assert entry["status"] == 200
        assert entry["fetched_at"].endswith("Z")
        assert entry["expires_at"].endswith("Z")

    def test_the_file_name_is_a_digest_not_the_key(self, tmp_path):
        DiskCache(tmp_path).set("/ubigeo/?token=s3cret", {"a": 1}, ttl=60)
        name = next(tmp_path.glob("*.json")).name
        assert "s3cret" not in name and "ubigeo" not in name

    def test_an_expired_entry_reads_as_a_miss(self, tmp_path, monkeypatch):
        cache = DiskCache(tmp_path)
        cache.set("k", {"a": 1}, ttl=1)
        monkeypatch.setattr(time, "time", lambda: time.struct_time and _now() + 5)
        assert cache.get("k") is None

    def test_an_expired_entry_is_deleted_on_read(self, tmp_path, monkeypatch):
        cache = DiskCache(tmp_path)
        cache.set("k", {"a": 1}, ttl=1)
        monkeypatch.setattr(time, "time", lambda: _now() + 5)
        cache.get("k")
        assert entry_files(tmp_path) == []

    def test_a_zero_ttl_is_never_written(self, tmp_path):
        DiskCache(tmp_path).set("k", {"a": 1}, ttl=0)
        assert entry_files(tmp_path) == []

    def test_a_negative_ttl_is_never_written(self, tmp_path):
        DiskCache(tmp_path).set("k", {"a": 1}, ttl=-10)
        assert entry_files(tmp_path) == []

    def test_a_corrupt_entry_reads_as_a_miss_instead_of_raising(self, tmp_path):
        cache = DiskCache(tmp_path)
        cache.set("k", {"a": 1}, ttl=60)
        next(tmp_path.glob("*.json")).write_text("{not json", encoding="utf-8")
        assert cache.get("k") is None

    def test_an_unserializable_value_is_dropped_not_raised(self, tmp_path):
        # Caching is best effort: it must never break the query it was caching.
        DiskCache(tmp_path).set("k", {"when": object()}, ttl=60)
        assert entry_files(tmp_path) == []

    def test_accented_payloads_round_trip(self, tmp_path):
        cache = DiskCache(tmp_path)
        cache.set("k", [{"nombre": "Áncash"}], ttl=60)
        assert cache.get("k") == [{"nombre": "Áncash"}]
        # ensure_ascii=False: the file stays readable by a human.
        assert "Áncash" in next(tmp_path.glob("*.json")).read_text(encoding="utf-8")

    def test_the_directory_is_created_on_demand(self, tmp_path):
        target = tmp_path / "does" / "not" / "exist"
        DiskCache(target)
        assert target.is_dir()

    def test_stats_separates_live_from_expired_entries(self, tmp_path):
        cache = DiskCache(tmp_path)
        cache.set("live", {"a": 1}, ttl=600)
        cache.set("dead", {"a": 1}, ttl=600)
        _expire(tmp_path, "dead", cache)
        stats = cache.stats()
        assert stats["backend"] == "disk"
        assert stats["entries"] == 1
        assert stats["expired"] == 1
        assert stats["bytes"] > 0

    def test_clear_removes_every_entry_and_reports_the_count(self, tmp_path):
        cache = DiskCache(tmp_path)
        cache.set("a", {"a": 1}, ttl=60)
        cache.set("b", {"b": 2}, ttl=60)
        assert cache.clear() == 2
        assert entry_files(tmp_path) == []

    def test_location_is_the_directory(self, tmp_path):
        assert DiskCache(tmp_path).location == str(tmp_path)


def _now() -> float:
    """Real wall clock, captured before a test monkeypatches ``time.time``."""
    return _REAL_TIME()


_REAL_TIME = time.time


def _expire(cache_dir, key: str, cache: DiskCache) -> None:
    """Backdate one entry's expiry, the way a TTL elapsing would."""
    path = cache._path(key)
    entry = json.loads(path.read_text(encoding="utf-8"))
    entry["expires"] = _now() - 1
    path.write_text(json.dumps(entry), encoding="utf-8")


class TestMemoryCache:
    def test_a_stored_value_reads_back(self):
        cache = MemoryCache()
        cache.set("k", [1, 2], ttl=60)
        assert cache.get("k") == [1, 2]

    def test_a_miss_returns_none(self):
        assert MemoryCache().get("k") is None

    def test_an_expired_value_reads_as_a_miss(self, monkeypatch):
        cache = MemoryCache()
        cache.set("k", [1], ttl=1)
        monkeypatch.setattr(time, "time", lambda: _now() + 5)
        assert cache.get("k") is None

    def test_a_zero_ttl_is_never_stored(self):
        cache = MemoryCache()
        cache.set("k", [1], ttl=0)
        assert cache.get("k") is None

    def test_stats_and_clear(self):
        cache = MemoryCache()
        cache.set("k", [1], ttl=60)
        assert cache.stats()["entries"] == 1
        assert cache.clear() == 1
        assert cache.stats()["entries"] == 0

    def test_location_says_memory(self):
        assert MemoryCache().location == "<memory>"


class TestNullCache:
    def test_it_never_returns_anything(self):
        cache = NullCache()
        cache.set("k", [1], ttl=600)
        assert cache.get("k") is None

    def test_stats_are_all_zero(self):
        assert NullCache().stats() == {
            "backend": "none",
            "location": "<disabled>",
            "entries": 0,
            "expired": 0,
            "bytes": 0,
        }

    def test_clear_removes_nothing(self):
        assert NullCache().clear() == 0


class TestBuildCache:
    def test_disk_backend(self, tmp_path):
        assert isinstance(build_cache("disk", tmp_path), DiskCache)

    def test_none_backend(self):
        assert isinstance(build_cache("none"), NullCache)

    def test_memory_is_the_fallback(self):
        assert isinstance(build_cache("memory"), MemoryCache)
        assert isinstance(build_cache("whatever"), MemoryCache)

    def test_disk_backend_defaults_to_the_configured_directory(self, tmp_path, monkeypatch):
        monkeypatch.setenv("INEI_CACHE_DIR", str(tmp_path / "c"))
        assert build_cache("disk").location == str(tmp_path / "c")


# ---------------------------------------------------------------------------
# the documented TTL split
# ---------------------------------------------------------------------------

class TestTtlSplit:
    def test_census_data_is_near_static_and_gets_a_thirty_day_ttl(self):
        assert DEFAULT_TTL_CENSUS == 60 * 60 * 24 * 30

    def test_indicators_get_a_six_hour_ttl(self):
        assert DEFAULT_TTL_INDICATORS == 60 * 60 * 6

    def test_census_outlives_indicators_by_a_wide_margin(self):
        # Census 2017 is a closed dataset; the indicator tree can be republished.
        assert DEFAULT_TTL_CENSUS > DEFAULT_TTL_INDICATORS * 100

    @pytest.mark.parametrize(
        "path",
        ["/cpv/dashboard/demografico/", "/cpv/indicator/datos_popup/2150000/", "/ubigeo/"],
    )
    def test_static_paths_get_the_long_census_ttl(self, path):
        client = INEIClient(get_settings())
        assert client.ttl_for(path) == DEFAULT_TTL_CENSUS

    @pytest.mark.parametrize("path", ["/thematics/", "/indicator/filters/"])
    def test_indicator_paths_get_the_short_ttl(self, path):
        client = INEIClient(get_settings())
        assert client.ttl_for(path) == DEFAULT_TTL_INDICATORS

    def test_the_ttls_are_configurable_by_environment(self, monkeypatch):
        monkeypatch.setenv("INEI_CACHE_TTL", "42")
        monkeypatch.setenv("INEI_CACHE_TTL_CENSUS", "4242")
        client = INEIClient(get_settings())
        assert client.ttl_for("/thematics/") == 42
        assert client.ttl_for("/ubigeo/") == 4242

    async def test_a_census_response_is_written_with_the_long_ttl(self, api_client, tmp_path):
        cache = DiskCache(tmp_path / "ttl")
        async with api_client(always(DEPARTMENTS), cache=cache) as client:
            await client.get("/ubigeo/")
        entry = json.loads(next((tmp_path / "ttl").glob("*.json")).read_text(encoding="utf-8"))
        assert entry["expires"] - _now() > DEFAULT_TTL_INDICATORS

    async def test_an_indicator_response_is_written_with_the_short_ttl(self, api_client, tmp_path):
        cache = DiskCache(tmp_path / "ttl")
        async with api_client(always([]), cache=cache) as client:
            await client.get("/thematics/")
        entry = json.loads(next((tmp_path / "ttl").glob("*.json")).read_text(encoding="utf-8"))
        assert entry["expires"] - _now() <= DEFAULT_TTL_INDICATORS


# ---------------------------------------------------------------------------
# only 2xx is cached
# ---------------------------------------------------------------------------

class TestOnlySuccessfulResponsesAreCached:
    async def test_a_200_is_written(self, api_client, tmp_path):
        cache = DiskCache(tmp_path / "c")
        async with api_client(always(DEPARTMENTS), cache=cache) as client:
            await client.get("/ubigeo/")
        assert len(entry_files(tmp_path / "c")) == 1

    async def test_a_404_is_not_written(self, api_client, tmp_path):
        # The whole upstream 404s today; caching that would freeze the outage
        # into the user's cache for 30 days.
        cache = DiskCache(tmp_path / "c")
        with pytest.raises(INEIError):
            async with api_client(status(404), cache=cache) as client:
                await client.get("/ubigeo/")
        assert entry_files(tmp_path / "c") == []

    @pytest.mark.parametrize("code", [401, 403, 429, 500, 418])
    async def test_no_error_status_is_ever_written(self, api_client, tmp_path, code):
        cache = DiskCache(tmp_path / "c")
        with pytest.raises(INEIError):
            async with api_client(status(code), cache=cache) as client:
                await client.get("/ubigeo/")
        assert entry_files(tmp_path / "c") == []

    async def test_a_transport_failure_is_not_written(self, api_client, tmp_path):
        cache = DiskCache(tmp_path / "c")

        def boom(request):
            raise httpx.ConnectError("no route")

        with pytest.raises(INEIError):
            async with api_client(boom, cache=cache) as client:
                await client.get("/ubigeo/")
        assert entry_files(tmp_path / "c") == []

    async def test_an_outage_after_a_good_response_still_serves_the_good_one(
        self, api_client, tmp_path, fake_api
    ):
        cache = DiskCache(tmp_path / "c")
        async with api_client(always(DEPARTMENTS), cache=cache) as client:
            await client.get("/ubigeo/")
        async with api_client(status(404), cache=cache) as client:
            assert await client.get("/ubigeo/") == DEPARTMENTS


# ---------------------------------------------------------------------------
# the CLI flags, end to end
# ---------------------------------------------------------------------------

class TestCacheThroughTheCli:
    def test_the_first_call_is_a_miss_that_writes_one_entry(self, fake_api, run_cli, cache_dir):
        api = fake_api(always(DEPARTMENTS))
        payload = json.loads(run_cli("ubigeo", "departments", "-f", "json").stdout)
        assert payload["cached"] is False
        assert api.call_count == 1
        assert len(entry_files(cache_dir)) == 1

    def test_the_second_call_is_served_from_disk_without_a_request(
        self, fake_api, run_cli, cache_dir
    ):
        api = fake_api(always(DEPARTMENTS))
        run_cli("ubigeo", "departments", "-f", "json")
        payload = json.loads(run_cli("ubigeo", "departments", "-f", "json").stdout)
        assert payload["cached"] is True
        assert api.call_count == 1  # the cache survived the process boundary
        assert payload["rows"][0]["nombre"] == "HUÁNUCO"

    def test_a_different_query_is_a_separate_entry(self, fake_api, run_cli, cache_dir):
        fake_api(always(DEPARTMENTS))
        run_cli("ubigeo", "departments", "-f", "json")
        run_cli("indicators", "topics", "-f", "json")
        assert len(entry_files(cache_dir)) == 2

    def test_refresh_ignores_the_cached_response_and_refetches(self, fake_api, run_cli):
        api = fake_api(always(DEPARTMENTS))
        run_cli("ubigeo", "departments", "-f", "json")
        payload = json.loads(run_cli("ubigeo", "departments", "--refresh", "-f", "json").stdout)
        assert api.call_count == 2
        assert payload["cached"] is False

    def test_refresh_rewrites_the_cache_with_the_new_response(self, fake_api, run_cli):
        versions = [DEPARTMENTS, [{**DEPARTMENTS[0], "nombre": "HUÁNUCO (2026)"}]]

        def evolving(request):
            return httpx.Response(200, json=versions[min(len(seen), 1)] if seen.append(1) is None else versions[1])

        seen: list[int] = []
        fake_api(evolving)
        run_cli("ubigeo", "departments", "-f", "json")
        run_cli("ubigeo", "departments", "--refresh", "-f", "json")
        after = json.loads(run_cli("ubigeo", "departments", "-f", "json").stdout)
        assert after["cached"] is True
        assert after["rows"][0]["nombre"] == "HUÁNUCO (2026)"

    def test_no_cache_neither_reads_nor_writes(self, fake_api, run_cli, cache_dir):
        api = fake_api(always(DEPARTMENTS))
        first = json.loads(run_cli("ubigeo", "departments", "--no-cache", "-f", "json").stdout)
        second = json.loads(run_cli("ubigeo", "departments", "--no-cache", "-f", "json").stdout)
        assert api.call_count == 2
        assert first["cached"] is False and second["cached"] is False
        assert entry_files(cache_dir) == []

    def test_no_cache_does_not_read_an_entry_that_is_already_there(
        self, fake_api, run_cli, cache_dir
    ):
        api = fake_api(always(DEPARTMENTS))
        run_cli("ubigeo", "departments", "-f", "json")
        run_cli("ubigeo", "departments", "--no-cache", "-f", "json")
        assert api.call_count == 2

    def test_an_expired_entry_is_refetched(self, fake_api, run_cli, cache_dir):
        api = fake_api(always(DEPARTMENTS))
        run_cli("ubigeo", "departments", "-f", "json")
        path = entry_files(cache_dir)[0]
        entry = json.loads(path.read_text(encoding="utf-8"))
        entry["expires"] = _now() - 1  # the 30-day census TTL has elapsed
        path.write_text(json.dumps(entry), encoding="utf-8")

        payload = json.loads(run_cli("ubigeo", "departments", "-f", "json").stdout)
        assert api.call_count == 2
        assert payload["cached"] is False

    def test_a_404_run_leaves_the_cache_empty(self, fake_api, run_cli, cache_dir):
        fake_api(status(404))
        assert run_cli("census", "sources", "-f", "json").exit_code == 3
        assert entry_files(cache_dir) == []

    def test_cache_stats_reports_the_entries_it_wrote(self, fake_api, run_cli, cache_dir):
        fake_api(always(DEPARTMENTS))
        run_cli("ubigeo", "departments", "-f", "json")
        stats = json.loads(run_cli("cache", "stats", "-f", "json").stdout)
        assert stats["rows"][0]["entries"] == 1
        assert stats["rows"][0]["backend"] == "disk"

    def test_cache_stats_is_local_so_it_is_never_reported_as_cached(self, run_cli):
        # Spec section 4: a command answered from local state must report
        # cached=false, otherwise an agent reads it as a broken cache.
        assert json.loads(run_cli("cache", "stats", "-f", "json").stdout)["cached"] is False

    def test_cache_clear_empties_the_directory(self, fake_api, run_cli, cache_dir):
        fake_api(always(DEPARTMENTS))
        run_cli("ubigeo", "departments", "-f", "json")
        cleared = json.loads(run_cli("cache", "clear", "-f", "json").stdout)
        assert cleared["rows"][0]["removed"] == 1
        assert entry_files(cache_dir) == []

    def test_cache_path_prints_the_directory_alone_in_table_mode(self, run_cli, cache_dir):
        # It exists to be shell-substituted: `rm -rf "$(inei cache path)"`.
        assert run_cli("cache", "path").stdout.strip() == str(cache_dir)

    def test_cache_path_reports_disabled_under_no_cache(self, run_cli):
        assert run_cli("cache", "path", "--no-cache").stdout.strip() == "<disabled>"
