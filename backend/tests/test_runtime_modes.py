"""Runtime profile tests; configuration-only checks also run without SQLAlchemy."""

import importlib.util
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from app.config import Settings


class RuntimeModeTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)

    def settings(self, **overrides):
        return Settings(_env_file=None, **overrides)

    def preview(self, **overrides):
        values = dict(app_env="production", preview_auth_enabled=True,
                      preview_auth_username="preview", preview_auth_password="test-only-password",
                      database_url="sqlite:///:memory:")
        values.update(overrides)
        return self.settings(**values)

    def cloud(self, **overrides):
        values = dict(app_mode="cloud", app_env="production", demo_mode=False,
                      database_url="postgresql+psycopg://example.invalid/labnexus")
        values.update(overrides)
        return self.settings(**values)

    def test_default_local_retains_existing_defaults(self):
        settings = self.settings()
        self.assertEqual(settings.app_mode, "local")
        self.assertTrue(settings.is_local_runtime)
        self.assertTrue(settings.demo_mode)
        self.assertTrue(settings.database_url.endswith("/backend/data/labnexus.db"))
        self.assertFalse(settings.monitoring_lan_enabled)
        self.assertFalse(settings.is_hosted_demo)

    def test_explicit_local_preserves_institutional_sqlite_configuration(self):
        settings = self.settings(app_mode="local", app_env="test", demo_mode=False,
                                 database_url="sqlite:///existing-local.db",
                                 monitoring_operator_token="test-only-token")
        self.assertTrue(settings.is_local_runtime)
        self.assertFalse(settings.demo_mode)
        self.assertEqual(settings.database_url, "sqlite:///existing-local.db")
        self.assertEqual(settings.monitoring_operator_token, "test-only-token")

    def test_local_lan_configuration_remains_valid(self):
        with tempfile.TemporaryDirectory() as directory:
            certificate = Path(directory) / "test.crt"
            certificate.touch()
            settings = self.settings(app_mode="local", monitoring_lan_enabled=True,
                                     monitoring_lan_address="192.168.1.10",
                                     monitoring_lan_server_hostname="lab-mac.local",
                                     monitoring_lan_certificate_path=str(certificate),
                                     monitoring_lan_private_key_path=str(certificate),
                                     monitoring_lan_ca_certificate_path=str(certificate))
            self.assertTrue(settings.is_local_runtime)
            self.assertTrue(settings.monitoring_lan_enabled)

    def test_legacy_protected_preview_resolves_to_demo(self):
        settings = self.preview()
        self.assertEqual(settings.app_mode, "demo")
        self.assertTrue(settings.is_hosted_demo)
        self.assertFalse(settings.is_local_runtime)

    def test_explicit_render_preview(self):
        os.environ["RENDER"] = "true"
        settings = self.preview(app_mode="demo", database_url="sqlite:////app/data/labnexus.db")
        self.assertTrue(settings.is_hosted_demo)

    def test_public_demo_legacy_and_explicit_profiles(self):
        os.environ["VERCEL"] = "1"
        for mode in (None, "demo"):
            with self.subTest(app_mode=mode):
                settings = self.settings(app_mode=mode, app_env="production", public_demo_enabled=True,
                                         database_url="sqlite:////tmp/fictional-preview.db")
                self.assertTrue(settings.is_hosted_demo)
                self.assertFalse(settings.is_local_runtime)

    def test_unknown_mode_rejected(self):
        with self.assertRaisesRegex(ValueError, "app_mode"):
            self.settings(app_mode="hosted")

    def test_local_production_requires_an_explicit_safe_profile(self):
        for mode in (None, "local"):
            with self.subTest(app_mode=mode), self.assertRaisesRegex(ValueError, "APP_MODE=local"):
                self.settings(app_mode=mode, app_env="production")

    def test_local_mode_rejects_preview_flags(self):
        with self.assertRaisesRegex(ValueError, "APP_MODE=local"):
            self.preview(app_mode="local")

    def test_hosted_development_cannot_fall_back_to_local(self):
        for marker, value in (("VERCEL", "1"), ("VERCEL_URL", "example.invalid"),
                              ("RENDER", "true"), ("RENDER_EXTERNAL_URL", "https://example.invalid")):
            with self.subTest(marker=marker), patch.dict(os.environ, {marker: value}):
                with self.assertRaisesRegex(ValueError, "APP_ENV=production"):
                    self.settings(app_mode="local")

    def test_demo_requires_production_and_one_preview_flag(self):
        with self.assertRaisesRegex(ValueError, "APP_MODE=demo"):
            self.settings(app_mode="demo", app_env="production")
        with self.assertRaisesRegex(ValueError, "APP_MODE=demo"):
            self.preview(app_env="development")

    def test_demo_requires_fictional_records_and_sqlite(self):
        with self.assertRaisesRegex(ValueError, "DEMO_MODE=true"):
            self.preview(demo_mode=False)
        with self.assertRaisesRegex(ValueError, "require SQLite"):
            self.preview(database_url="postgresql://example.invalid/labnexus")

    def test_public_and_protected_preview_cannot_be_combined(self):
        os.environ["VERCEL"] = "1"
        with self.assertRaisesRegex(ValueError, "PREVIEW_AUTH_ENABLED must be false"):
            self.preview(public_demo_enabled=True, database_url="sqlite:////tmp/preview.db")

    def test_existing_vercel_tmp_database_boundary(self):
        os.environ["VERCEL"] = "1"
        with self.assertRaisesRegex(ValueError, "under /tmp"):
            self.preview(database_url="sqlite:////var/data/preview.db")

    def test_local_rejects_postgresql(self):
        with self.assertRaisesRegex(ValueError, "require SQLite"):
            self.settings(database_url="postgresql://example.invalid/labnexus")

    def test_cloud_requires_production(self):
        with self.assertRaisesRegex(ValueError, "APP_ENV=production"):
            self.cloud(app_env="development")

    def test_cloud_rejects_demo_and_preview_flags(self):
        for field in ("demo_mode", "public_demo_enabled", "preview_auth_enabled"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "both preview flags disabled"):
                self.cloud(**{field: True})

    def test_cloud_rejects_local_transport_and_operator_settings(self):
        for field, value in (("monitoring_lan_enabled", True), ("monitoring_lan_server_hostname", "lab.local"),
                             ("monitoring_lan_private_key_path", "private.key"), ("local_trusted_proxy", "frontend"),
                             ("monitoring_operator_token", "test-only-token")):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "cannot reuse local"):
                self.cloud(**{field: value})

    def test_cloud_rejects_external_ai_and_provider_keys(self):
        for field, value in (("ai_provider", "openai"), ("ai_troubleshooting_enabled", True),
                             ("groq_troubleshooting_enabled", True), ("groq_developer_demo_enabled", True),
                             ("groq_local_development_enabled", True), ("groq_api_key", "test-only-key")):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "External AI"):
                self.cloud(**{field: value})

    def test_cloud_rejects_sqlite_and_incomplete_postgresql_url(self):
        for url in ("sqlite:///local.db", "postgresql:///labnexus", "postgresql://example.invalid/"):
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "requires a PostgreSQL DATABASE_URL"):
                self.cloud(database_url=url)

    def test_other_provider_and_readiness_flags_cannot_enable_cloud(self):
        os.environ.update(CLOUD_AUTH_READY="true", POSTGRES_READY="true")
        with self.assertRaisesRegex(ValueError, "Hosted Cloud Mode is unavailable") as error:
            self.cloud(database_url="postgresql://test-user:test-only-password@example.invalid/labnexus")
        self.assertNotIn("test-only-password", str(error.exception))

    def test_isolated_cloud_configuration_and_rejections(self):
        safe = dict(database_url="postgresql://test@127.0.0.1/labnexus_test_phase4?sslmode=disable",
                    cloud_isolated_test=True, app_public_base_url="https://labnexus.test",
                    cors_origins="https://labnexus.test", cloud_rate_limit_secret="x" * 32)
        self.assertTrue(self.cloud(**safe).is_cloud_runtime)
        self.assertFalse(self.cloud(**safe).cloud_agent_enabled)
        self.assertTrue(self.cloud(**safe, cloud_agent_enabled=True).cloud_agent_enabled)
        with self.assertRaises(ValueError):
            self.settings(cloud_agent_enabled=True)
        for overrides in ({"cloud_isolated_test":False}, {"database_url":"postgresql://test@127.0.0.1/live"},
                          {"database_url":"postgresql://test@remote.invalid/labnexus_test_phase4"},
                          {"app_public_base_url":"http://labnexus.test"}, {"cors_origins":"*"},
                          {"cloud_rate_limit_secret":"short"}, {"ai_fallback_enabled":False}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.cloud(**{**safe, **overrides})
        with patch.dict(os.environ, {"RENDER":"true"}), self.assertRaisesRegex(ValueError, "Hosted Cloud Mode is unavailable"):
            self.cloud(**safe, cloud_agent_enabled=True)

    def test_environment_selects_profile_without_falling_back(self):
        os.environ.update(APP_MODE="cloud", APP_ENV="production", DEMO_MODE="false",
                          DATABASE_URL="postgresql://example.invalid/labnexus")
        with self.assertRaisesRegex(ValueError, "Hosted Cloud Mode is unavailable"):
            self.settings()

    @unittest.skipUnless(importlib.util.find_spec("sqlalchemy"), "SQLAlchemy not installed")
    def test_cloud_fails_before_database_engine_can_connect(self):
        backend = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            isolated_backend = Path(directory) / "backend"
            shutil.copytree(backend / "app", isolated_backend / "app",
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            database = Path(directory) / "should-not-exist" / "blocked.db"
            for url, message in ((f"sqlite:///{database}", "requires a PostgreSQL DATABASE_URL"),
                                 ("postgresql+psycopg://user:test-only-password@example.invalid/labnexus",
                                  "Hosted Cloud Mode is unavailable")):
                with self.subTest(message=message):
                    environment = dict(os.environ, PYTHONPATH=str(isolated_backend), APP_MODE="cloud",
                                       APP_ENV="production", DEMO_MODE="false", DATABASE_URL=url)
                    process = subprocess.run([sys.executable, "-c", "import app.config; app.config.Settings.model_config.update(env_file=None); import app.database"], env=environment, cwd=isolated_backend,
                                             capture_output=True, text=True, timeout=15)
                    self.assertNotEqual(process.returncode, 0)
                    self.assertIn(message, process.stderr)
                    self.assertNotIn("test-only-password", process.stderr)
                    self.assertFalse(database.parent.exists())


if __name__ == "__main__":
    unittest.main()
