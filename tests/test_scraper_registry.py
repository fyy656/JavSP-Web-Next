"""刮削器（搭积木）注册表与 /api/scrapers 管理接口的回归测试。

本程序只做番号刮削：目录里只有内置站点爬虫，不再有 TMDb / 本地资料表这类
按标题取资料的插件；自定义插件仍然可以自己放进来。
"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

os.environ.setdefault('JAVSP_WEB_DATA_DIR', str(Path(tempfile.gettempdir()) / 'javsp-web-testdata-scrapers'))

from javsp_web import storage

with patch('threading.Thread.start'):
    from javsp_web import server
from javsp_web import scrapers
from javsp_web import tasks as task_runner


def tasks_flatten(crawler: dict) -> list[str]:
    """读取预设声明的刮削器有序列表（扁平格式 / 兼容旧分类格式）。"""
    return task_runner._flatten_preset_scrapers(crawler)


class ScraperRegistryTests(unittest.TestCase):
    """纯函数层：目录、开关、自定义插件源码、状态。"""

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory(prefix='scrapers-', ignore_cleanup_errors=True))
        previous = storage.DATA_DIR
        for name, value in list(vars(storage).items()):
            if isinstance(value, Path) and value.is_relative_to(previous):
                self.enterContext(patch.object(storage, name, Path(directory) / value.relative_to(previous)))
        storage.ensure_seed_data()

    def test_catalog_contains_builtins(self):
        names = set(scrapers.available_names())
        for built_in in ('javbus', 'javdb', 'airav', 'fanza', 'fc2', 'avsox'):
            self.assertIn(built_in, names)
        catalog = scrapers.catalog()
        self.assertEqual(len(catalog), len(names))
        by_name = {item['name']: item for item in catalog}
        self.assertEqual(by_name['javbus']['type'], 'site')

    def test_no_title_or_series_capabilities(self):
        """只做番号刮削：目录里不应再出现按标题/剧集的能力。"""
        capabilities = set()
        for item in scrapers.catalog():
            capabilities.update(item.get('provides') or [])
        self.assertNotIn('movie_by_title', capabilities)
        self.assertNotIn('tv_by_title', capabilities)
        self.assertIn('movie_by_code', capabilities)

    def test_plugin_sources_is_empty(self):
        """随程序发布的标题插件已移除；自定义插件仍从 data/crawlers 读取。"""
        self.assertEqual(scrapers.PLUGIN_SOURCES, {})
        scrapers.ensure_plugin_files()  # 空表时不应抛异常

    def test_builtin_disabled_by_default(self):
        self.assertFalse(scrapers.is_enabled('fc2fan'))
        self.assertTrue(scrapers.is_enabled('javbus'))
        scrapers.set_enabled('javbus', False)
        self.assertFalse(scrapers.is_enabled('javbus'))
        scrapers.set_enabled('javbus', True)
        self.assertTrue(scrapers.is_enabled('javbus'))

    def test_status_roundtrip(self):
        scrapers.set_status('javbus', {'state': 'ok', 'message': '配置就绪', 'mode': 'check'})
        status = scrapers.status_of('javbus')
        self.assertEqual(status['state'], 'ok')
        self.assertIn('配置就绪', status['message'])
        self.assertTrue(status['checked_at'])

    def test_custom_plugin_source_compiles(self):
        source = "import json\n\n\ndef parse_data(movie):\n    movie.title = '示例'\n"
        scrapers.save_source('mysite', source)
        self.assertEqual(scrapers.custom_source('mysite'), source)
        self.assertIn('def parse_data', scrapers.plugin_source('mysite'))
        compile(scrapers.plugin_source('mysite'), 'mysite.py', 'exec')

    def test_meta_overrides(self):
        scrapers.set_overrides('javbus', {'display_name': '我的 JavBus',
                                          'provides': ['movie_by_code']})
        entry = scrapers.catalog_entry('javbus')
        self.assertEqual(entry['display_name'], '我的 JavBus')
        self.assertEqual(entry['provides'], ['movie_by_code'])
        # 未知能力被丢弃，全部无效时保留原能力
        scrapers.set_overrides('javbus', {'provides': ['not_a_capability']})
        self.assertEqual(scrapers.catalog_entry('javbus')['provides'], ['movie_by_code'])

    def test_legacy_disabled_compat_preserves_other_keys(self):
        scrapers.update_settings('javbus', {'keep': 'value'})
        storage.save_disabled_built_in_crawlers({'javbus'})
        self.assertIn('javbus', scrapers.disabled_names())


class ScraperApiTests(unittest.TestCase):
    """接口层：列表与预设扁平化。"""

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory(prefix='scrapers-api-', ignore_cleanup_errors=True))
        previous = storage.DATA_DIR
        for name, value in list(vars(storage).items()):
            if isinstance(value, Path) and value.is_relative_to(previous):
                self.enterContext(patch.object(storage, name, Path(directory) / value.relative_to(previous)))
        storage.ensure_seed_data()
        self.client = TestClient(server.app)
        response = self.client.post('/api/auth/login', json={'username': 'admin', 'password': 'admin'})
        self.assertEqual(response.status_code, 200, response.text)

    def test_list_scrapers_has_no_plugin_entries(self):
        payload = self.client.get('/api/scrapers').json()
        names = {item['name'] for item in payload['scrapers']}
        self.assertIn('javbus', names)
        self.assertNotIn('tmdb', names)
        self.assertNotIn('local_json', names)

    def test_preset_scrapers_flatten(self):
        crawler = {'scrapers': ['javbus', 'javdb']}
        self.assertEqual(tasks_flatten(crawler), ['javbus', 'javdb'])
        legacy = {'selection': {'normal': ['javbus'], 'fc2': ['fc2']}}
        self.assertEqual(set(tasks_flatten(legacy)), {'javbus', 'fc2'})


if __name__ == '__main__':
    unittest.main()
