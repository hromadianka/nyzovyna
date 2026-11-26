import importlib

from django.test import SimpleTestCase


def prod_settings():
    return importlib.import_module('anarchia.settings')


class ProductionSettingsTests(SimpleTestCase):
    def test_database_connection_is_pinned_to_utf8mb4(self):
        options = prod_settings().DATABASES['default']['OPTIONS']
        self.assertEqual(options.get('charset'), 'utf8mb4')

    def test_database_connection_keeps_strict_mode(self):
        options = prod_settings().DATABASES['default']['OPTIONS']
        self.assertIn('STRICT_TRANS_TABLES', options.get('init_command', ''))


def settings_with_env(**overrides):
    """Execute settings.py afresh, as if the process had been started with these environment variables."""
    import importlib.util
    import os
    from unittest import mock

    spec = importlib.util.spec_from_file_location('settings_under_test', prod_settings().__file__)
    module = importlib.util.module_from_spec(spec)
    env = {k: v for k, v in os.environ.items() if k != 'DATABASE_SSL'}
    env.update(overrides)
    with mock.patch.dict(os.environ, env, clear=True):
        spec.loader.exec_module(module)
    return module


class DatabaseTlsTests(SimpleTestCase):
    """A managed database such as TiDB Cloud accepts TLS connections only; JawsDB must keep working without it."""

    def test_tls_is_off_unless_asked_for(self):
        options = settings_with_env().DATABASES['default']['OPTIONS']
        self.assertNotIn('ssl', options)

    def test_tls_uses_the_bundled_ca_certificates_when_enabled(self):
        import certifi
        options = settings_with_env(DATABASE_SSL='1').DATABASES['default']['OPTIONS']
        self.assertEqual(options.get('ssl'), {'ca': certifi.where()})

    def test_tls_does_not_replace_the_pinned_connection_options(self):
        options = settings_with_env(DATABASE_SSL='1').DATABASES['default']['OPTIONS']
        self.assertEqual(options.get('charset'), 'utf8mb4')
        self.assertIn('STRICT_TRANS_TABLES', options.get('init_command', ''))

    def test_any_other_value_leaves_tls_off(self):
        for value in ('', '0', 'false'):
            options = settings_with_env(DATABASE_SSL=value).DATABASES['default']['OPTIONS']
            self.assertNotIn('ssl', options, value)

    def test_persistent_connections_are_checked_before_reuse(self):
        self.assertTrue(settings_with_env().DATABASES['default'].get('CONN_HEALTH_CHECKS'))


class HostAndOriginTests(SimpleTestCase):
    """The service answers on its Railway domain and accepts logins and forms posted from it."""

    def test_default_hosts_and_origins_are_the_production_site(self):
        module = settings_with_env(RAILWAY_PUBLIC_DOMAIN='', ALLOWED_HOSTS='', CSRF_TRUSTED_ORIGINS='')
        self.assertIn('nyzovyna.com', module.ALLOWED_HOSTS)
        self.assertEqual(module.CSRF_TRUSTED_ORIGINS, ['https://nyzovyna.com', 'https://www.nyzovyna.com'])

    def test_railway_public_domain_is_allowed_as_host_and_origin(self):
        module = settings_with_env(RAILWAY_PUBLIC_DOMAIN='nyz-production.up.railway.app')
        self.assertIn('nyz-production.up.railway.app', module.ALLOWED_HOSTS)
        self.assertIn('https://nyz-production.up.railway.app', module.CSRF_TRUSTED_ORIGINS)

    def test_extra_hosts_and_origins_come_from_comma_separated_variables(self):
        module = settings_with_env(ALLOWED_HOSTS='a.example, b.example,', CSRF_TRUSTED_ORIGINS='https://a.example')
        self.assertIn('a.example', module.ALLOWED_HOSTS)
        self.assertIn('b.example', module.ALLOWED_HOSTS)
        self.assertNotIn('', module.ALLOWED_HOSTS)
        self.assertIn('https://a.example', module.CSRF_TRUSTED_ORIGINS)

    def test_railway_healthcheck_host_is_allowed(self):
        self.assertIn('healthcheck.railway.app', settings_with_env().ALLOWED_HOSTS)


class CloudinaryAccountTests(SimpleTestCase):
    """Moving to another Cloudinary account must take a change of variables, not a deploy."""

    def test_cloud_name_comes_from_the_environment(self):
        module = settings_with_env(CLOUDINARY_CLOUD_NAME='some-cloud')
        self.assertEqual(module.CLOUDINARY_STORAGE['CLOUD_NAME'], 'some-cloud')


class ProductionLoggingTests(SimpleTestCase):
    def emit(self, logger_name, level):
        import contextlib
        import copy
        import io
        import logging
        import logging.config

        from django.utils.log import DEFAULT_LOGGING
        stream = io.StringIO()
        saved = {name: (logging.getLogger(name).handlers[:], logging.getLogger(name).level) for name in
                 ('', 'django', 'django.request', 'app')}
        with contextlib.redirect_stdout(stream):
            try:
                logging.config.dictConfig(copy.deepcopy(DEFAULT_LOGGING))
                logging.config.dictConfig(copy.deepcopy(prod_settings().LOGGING))
                logging.getLogger(logger_name).log(level, 'probe message %s', logger_name)
            finally:
                for name, (handlers, lvl) in saved.items():
                    logging.getLogger(name).handlers[:] = handlers
                    logging.getLogger(name).setLevel(lvl)
        return stream.getvalue()

    def test_request_errors_reach_stdout_when_debug_is_off(self):
        import logging
        self.assertIn('probe message django.request', self.emit('django.request', logging.ERROR))

    def test_application_warnings_reach_stdout(self):
        import logging
        self.assertIn('probe message app.views', self.emit('app.views', logging.WARNING))

    def test_log_lines_carry_a_timestamp_and_level(self):
        import logging
        self.assertRegex(self.emit('django.request', logging.ERROR), r'\d{4}-\d{2}-\d{2}.*ERROR')


class DeploymentFilesTests(SimpleTestCase):
    def read(self, name):
        from pathlib import Path
        return (Path(prod_settings().BASE_DIR) / name).read_text(encoding='utf-8')

    def test_migrations_run_in_the_release_phase(self):
        self.assertRegex(self.read('Procfile'), r'(?m)^release:\s*python manage.py migrate')

    def test_web_process_sets_workers_timeout_and_request_logging(self):
        web = [line for line in self.read('Procfile').splitlines() if line.startswith('web:')][0]
        for flag in ('--workers', '--timeout', '--access-logfile', '--max-requests'):
            with self.subTest(flag=flag):
                self.assertIn(flag, web)

    def test_menu_cache_expires_within_a_minute_so_workers_converge(self):
        import re
        base = self.read('templates/base.html')
        for ttl in re.findall(r'{% cache (\d+) ', base):
            with self.subTest(ttl=ttl):
                self.assertLessEqual(int(ttl), 60)

    def test_one_off_slug_rewrite_script_is_not_in_the_repository(self):
        from pathlib import Path
        self.assertFalse((Path(prod_settings().BASE_DIR) / 'fill_slugs.py').exists())


class DependencyTests(SimpleTestCase):
    def requirement_names(self):
        from pathlib import Path

        from django.conf import settings
        lines = (Path(settings.BASE_DIR) / 'requirements.txt').read_text().splitlines()
        return {line.split('==')[0].strip().lower() for line in lines if line.strip() and not line.startswith('#')}

    def test_cryptography_is_pinned_because_pymysql_needs_it_for_mysql_8_login(self):
        """MySQL 8 authenticates with caching_sha2_password; without cryptography PyMySQL raises RuntimeError on
        every connection, so the whole site answers 500. A virtualenv that still has the package hides this."""
        self.assertIn('cryptography', self.requirement_names())
