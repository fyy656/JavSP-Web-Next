"""刮削器（爬虫）注册表 —— 「搭积木」模式的后端积木库。

设计目标
========
* 后台预先写好各种刮削器：内置站点爬虫（vendor/JavSP/javsp/web/*.py）+
  用户自定义的插件刮削器（data/crawlers/*.py）。本程序只做番号刮削，
  不再内置按标题/剧集取资料的插件。
* 每块积木都有稳定的 id（= 引擎里的模块名）、展示名、说明、类型、
  推荐分类、以及可编辑的配置项（settings_schema）。
* 用户在管理页只做「启用 / 停用 + 编辑配置」，在预设页勾选要用的积木，
  不必再接触原始模块名。
* 持久化放在 data/crawler-settings.json（沿用旧的 crawler-settings 文件，
  向后兼容 disabled_built_ins）。该文件同时会作为运行时配置通过环境变量
  JAVSP_WEB_SCRAPER_SETTINGS 传给引擎子进程，插件刮削器直接读取。

新增一块积木只需两步：在 CATALOG 加一条定义，在 PLUGIN_SOURCES 加源码
（内置站点爬虫则无需源码，引擎自带）。插件源码遵循引擎约定：
模块级 ``parse_data(movie: MovieInfo)``，就地填充字段。
当前 PLUGIN_SOURCES 为空：自定义刮削器从 data/crawlers 读取。
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .timeutils import now_iso

__all__ = [
    "CATALOG", "PLUGIN_SOURCES", "CAPABILITIES", "PATHS",
    "STATUS_STATES", "HTTP_STATUS_HINTS",
    "catalog", "catalog_entry", "available_names", "resolve_path",
    "disabled_names", "is_enabled", "set_enabled", "get_settings",
    "public_settings", "update_settings", "get_overrides", "set_overrides",
    "status_of", "all_statuses", "set_status", "set_statuses",
    "make_status", "status_from_error", "evaluate_result",
    "plugin_source", "ensure_plugin_files", "save_source", "restore_source",
    "custom_source", "delete_source",
    "settings_file_path", "runtime_env", "reserved_names", "validate_name",
]

_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_SECRET_KEYS = {"api_key", "apikey", "token", "password", "secret", "key"}


# ---------------------------------------------------------------------------
# 1. 积木定义
# ---------------------------------------------------------------------------

def _field(key: str, label: str, *, secret: bool = False, required: bool = False,
           default: str = "", placeholder: str = "", help_text: str = "") -> dict:
    return {
        "key": key, "label": label, "type": "password" if secret else "text",
        "secret": secret, "required": required, "default": default,
        "placeholder": placeholder, "help": help_text,
    }


# 能力（capability）—— 刮削器「能做什么」。
#
# 这是**后端内部概念**，用户不需要理解，也不能在界面上修改：
#   * 它只用于「可用性检测」挑样本、以及任务构建时的兼容层；
#   * 用户选刮削器时，看到的就是一个扁平列表，不按能力分组。
#
# 真实抓取时所有选中的刮削器会**并发**执行，结果按顺序逐字段合并
# （上游 info_summary 的既有行为：前一个来源拿到的字段优先）。
CAPABILITIES: dict[str, dict] = {
    "movie_by_code": {"label": "番号刮削", "description": "按番号取影片资料"},
    "actress_by_code": {"label": "演员（番号）", "description": "按番号取演员信息"},
    "actress_by_name": {"label": "演员（姓名）", "description": "按演员名取资料"},
    "series_by_code": {"label": "系列", "description": "按番号取系列信息"},
    "genre_catalog": {"label": "分类目录", "description": "拉取站点分类列表"},
}


def _def(name: str, display_name: str, kind: str, scraper_type: str,
         provides: list[str], fields: list[str], description: str,
         homepage: str = "", sample: str = "", sample_capability: str = "",
         settings_schema: list[dict] | None = None,
         enabled_by_default: bool = True) -> dict:
    """登记一块积木。

    provides:  能力列表（CAPABILITIES 的键）；仅后端内部使用
    fields:    能产出哪些 MovieInfo 字段（仅用于展示）
    sample:    可用性检测使用的查询样本；为空表示无法检测
    sample_capability: 该样本验证的是哪一个能力（默认取 provides 的第一个）
    """
    for capability in provides:
        if capability not in CAPABILITIES:
            raise ValueError(f"未知能力 {capability!r}（{name}）")
    return {
        "name": name,
        "display_name": display_name,
        "kind": kind,                       # built_in | plugin | custom
        "type": scraper_type,               # site | api | local
        "provides": provides,               # 能力：调度依据
        "fields": fields,                   # 可产出的资料字段
        "description": description,
        "homepage": homepage,
        "sample": sample,
        "sample_capability": sample_capability or (provides[0] if provides else ""),
        "settings_schema": settings_schema or [],
        "enabled_by_default": enabled_by_default,
    }


# 内置站点爬虫：源码由 vendor/JavSP 提供，这里只登记展示信息、能力与默认开关。
# sample 是可用性检测的真实查询样本；不同站点的番号格式不同，必须分别指定。
CATALOG: list[dict] = [
    _def("airav", "AirAV", "built_in", "site",
         provides=["movie_by_code"],
         fields=["title", "cover", "genre", "actress", "plot", "preview_pics"],
         description="AirAV 影片资料，JSON 接口，含剧情、演员与预览图。",
         homepage="https://www.airav.wiki", sample="SSIS-001"),
    _def("avsox", "AVSOX", "built_in", "site",
         provides=["movie_by_code"],
         fields=["title", "cover", "genre", "actress", "duration"],
         description="AVSOX 镜像站，适合无码与 FC2 影片，封面质量较好。",
         homepage="https://avsox.click", sample="030919_047"),
    _def("avwiki", "AVWiki", "built_in", "site",
         provides=["actress_by_name", "movie_by_code"],
         fields=["title", "cover", "actress", "series"],
         description="AVWiki 聚合资料，收录演员与系列信息，可按演员名查询。",
         homepage="https://av-wiki.net", sample="三上悠亜", sample_capability="actress_by_name"),
    _def("dl_getchu", "DL Getchu", "built_in", "site",
         provides=["movie_by_code"],
         fields=["title", "cover", "genre", "actress"],
         description="Getchu 同人 / 动画影片资料。", sample="GETCHU-123456"),
    _def("fanza", "FANZA", "built_in", "site",
         provides=["movie_by_code"],
         fields=["title", "cover", "plot", "genre", "actress", "duration", "score"],
         description="FANZA（DMM）官方资料，字段最完整；按 CID 查询。",
         homepage="https://www.dmm.co.jp", sample="ssis00127"),
    _def("fc2", "FC2", "built_in", "site",
         provides=["movie_by_code"],
         fields=["title", "cover", "genre", "actress", "score"],
         description="FC2 影片官方资料（JSON 接口）。",
         homepage="https://adult.contents.fc2.com", sample="FC2-1234567"),
    _def("fc2fan", "FC2Fan（本地镜像）", "built_in", "local",
         provides=["movie_by_code"],
         fields=["title", "cover", "genre", "actress"],
         description="已关站，需要配置本地镜像目录才能使用；默认停用。",
         sample="FC2-1234567", enabled_by_default=False),
    _def("fc2ppvdb", "FC2PPVDB", "built_in", "site",
         provides=["movie_by_code"],
         fields=["title", "cover", "genre", "actress"],
         description="FC2 PPV 资料库，补充 FC2 影片字段。", sample="FC2-1234567"),
    _def("gyutto", "Gyutto", "built_in", "site",
         provides=["movie_by_code"],
         fields=["title", "cover", "genre"],
         description="Gyutto 同人影片资料。", sample="GYUTTO-123456"),
    _def("jav321", "Jav321", "built_in", "site",
         provides=["movie_by_code"],
         fields=["title", "cover", "genre", "actress", "score"],
         description="Jav321 聚合站，含制作商与评分。", sample="SSIS-001"),
    _def("javbus", "JavBus", "built_in", "site",
         provides=["movie_by_code", "actress_by_code"],
         fields=["title", "cover", "genre", "actress", "preview_pics"],
         description="JavBus 影片资料，封面与剧照较全。",
         homepage="https://www.seedmm.help", sample="SSIS-001"),
    _def("javdb", "JavDB", "built_in", "site",
         provides=["movie_by_code", "actress_by_code", "series_by_code"],
         fields=["title", "cover", "genre", "actress", "score", "preview_pics"],
         description="JavDB 资料站，类型标签与评分较准，封面可能带水印。",
         homepage="https://javdb.com", sample="SSIS-001"),
    _def("javlib", "JavLibrary", "built_in", "site",
         provides=["movie_by_code"],
         fields=["title", "cover", "genre", "actress", "director", "score"],
         description="JavLibrary 资料，含导演、发行商与用户评分。",
         homepage="https://www.y78k.com", sample="SSIS-001"),
    _def("javmenu", "JavMenu", "built_in", "site",
         provides=["movie_by_code"],
         fields=["title", "cover", "genre", "actress"],
         description="JavMenu 聚合页，常用于 FC2 影片。", sample="FC2-1234567"),
    _def("mgstage", "MGStage", "built_in", "site",
         provides=["movie_by_code"],
         fields=["title", "cover", "genre", "actress", "duration", "score"],
         description="MGStage 官方资料，含时长与评分。", sample="SSIS-001"),
    _def("njav", "NJav", "built_in", "site",
         provides=["movie_by_code"],
         fields=["title", "cover", "genre", "actress"],
         description="NJav 影片资料站。", sample="SSIS-001"),
    _def("prestige", "Prestige", "built_in", "site",
         provides=["movie_by_code"],
         fields=["title", "cover", "genre", "actress"],
         description="Prestige（蚊香社）官方资料。", sample="SSIS-001"),
    _def("arzon", "Arzon", "built_in", "site",
         provides=["movie_by_code"],
         fields=["title", "cover", "genre", "actress"],
         description="Arzon 影片资料。", sample="SSIS-001"),
    _def("arzon_iv", "Arzon IV", "built_in", "site",
         provides=["movie_by_code"],
         fields=["title", "cover", "genre", "actress"],
         description="Arzon 独立影片资料。", sample="SSIS-001"),
]

CATALOG_BY_NAME = {item["name"]: item for item in CATALOG}


# ---------------------------------------------------------------------------
# 2. 插件源码（随程序发布，激活时物化到 data/crawlers/ 供引擎按模块名导入）
# ---------------------------------------------------------------------------

PLUGIN_SOURCES: dict[str, str] = {}


# ---------------------------------------------------------------------------
# 3. 存储（data/crawler-settings.json，向后兼容旧的 disabled_built_ins）
# ---------------------------------------------------------------------------

def _state_file() -> Path:
    from .storage import CRAWLER_SETTINGS_FILE
    return CRAWLER_SETTINGS_FILE


def _custom_dir() -> Path:
    from .storage import CUSTOM_CRAWLERS_DIR
    return CUSTOM_CRAWLERS_DIR


def _read_state() -> dict:
    from .storage import read_crawler_settings
    return read_crawler_settings()


def _write_state(state: dict) -> None:
    from .storage import write_crawler_settings
    write_crawler_settings(state)


def settings_file_path() -> str:
    return str(_state_file())


def runtime_env() -> dict[str, str]:
    """传给引擎 / 测试子进程的环境变量（只传路径，不把密钥放进环境）。"""
    return {"JAVSP_WEB_SCRAPER_SETTINGS": settings_file_path()}


def validate_name(name: str) -> bool:
    return bool(_NAME_RE.fullmatch(str(name or "")))


def reserved_names() -> set[str]:
    """不允许用户自定义爬虫占用的名字。"""
    return set(CATALOG_BY_NAME) | set(PLUGIN_SOURCES)


def plugin_source(name: str) -> str | None:
    """返回插件当前生效的源码（优先用户编辑过的文件）。"""
    if name not in PLUGIN_SOURCES:
        return None
    path = _custom_dir() / f"{name}.py"
    try:
        if path.is_file():
            return path.read_text(encoding="utf-8")
    except OSError:
        pass
    return PLUGIN_SOURCES[name]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ensure_plugin_files() -> None:
    """把随程序发布的插件源码物化到 data/crawlers/，让引擎可按模块名导入。

    用 <name>.py.revision 记录「上次写入的源码哈希」：
      文件不存在            → 写入源码 + revision
      文件与 revision 一致  → 用户没改过，可安全更新
      文件被用户改过        → 保留用户版本，不覆盖
    """
    directory = _custom_dir()
    directory.mkdir(parents=True, exist_ok=True)
    for name, source in PLUGIN_SOURCES.items():
        path = directory / f"{name}.py"
        revision = directory / f"{name}.py.revision"
        shipped = _sha(source)
        try:
            if not path.is_file():
                path.write_text(source, encoding="utf-8")
                revision.write_text(shipped, encoding="utf-8")
                continue
            if not revision.is_file():
                continue  # 用户自建或手工修改过，永不覆盖
            if revision.read_text(encoding="utf-8").strip() != _sha(path.read_text(encoding="utf-8")):
                continue  # 用户编辑过
            current = path.read_text(encoding="utf-8")
            if current != source:
                path.write_text(source, encoding="utf-8")
                revision.write_text(shipped, encoding="utf-8")
        except OSError:
            continue


def save_source(name: str, source: str) -> None:
    """保存用户编辑的源码，并标记为「用户所有」，避免后续同步覆盖。"""
    if not validate_name(name):
        raise ValueError("刮削器名称无效")
    directory = _custom_dir()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{name}.py").write_text(source, encoding="utf-8")
    revision = directory / f"{name}.py.revision"
    try:
        revision.unlink(missing_ok=True)  # 无 revision = 用户所有
    except OSError:
        pass


def restore_source(name: str) -> str:
    """恢复插件随程序发布的原始源码。"""
    if name not in PLUGIN_SOURCES:
        raise ValueError("该刮削器没有随程序发布的源码")
    source = PLUGIN_SOURCES[name]
    directory = _custom_dir()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{name}.py").write_text(source, encoding="utf-8")
    (directory / f"{name}.py.revision").write_text(_sha(source), encoding="utf-8")
    return source


def custom_source(name: str) -> str | None:
    """读取自定义积木的源码（插件优先返回当前生效源码）。"""
    if not validate_name(name):
        return None
    plugin = plugin_source(name)
    if plugin is not None:
        return plugin
    try:
        path = _custom_dir() / f"{name}.py"
        if path.is_file():
            return path.read_text(encoding="utf-8")
    except OSError:
        pass
    return None


def delete_source(name: str) -> bool:
    """删除自定义积木的源码与 revision 文件，返回是否真的删掉了文件。"""
    if not validate_name(name):
        return False
    directory = _custom_dir()
    path = (directory / f"{name}.py").resolve()
    if path.parent != directory.resolve() or not path.is_file():
        return False
    try:
        path.unlink()
        (directory / f"{name}.py.revision").unlink(missing_ok=True)
    except OSError:
        return False
    return True


# ---------------------------------------------------------------------------
# 4. 目录 / 开关 / 配置 / 状态
# ---------------------------------------------------------------------------

def _discovered_custom_names() -> list[str]:
    directory = _custom_dir()
    names = set()
    try:
        for path in directory.glob("*.py"):
            if path.stem.startswith("_"):
                continue
            if path.stem in CATALOG_BY_NAME:
                continue  # 插件 / 内置同名文件不重复登记
            names.add(path.stem)
    except OSError:
        pass
    return sorted(names)


def available_names() -> list[str]:
    return list(CATALOG_BY_NAME) + _discovered_custom_names()


def disabled_names() -> set[str]:
    state = _read_state()
    names = set()
    for key in ("disabled", "disabled_built_ins"):
        value = state.get(key, [])
        if isinstance(value, list):
            names.update(str(item).strip() for item in value if str(item).strip())
    # 默认停用的积木：没有显式记录时按 enabled_by_default 处理
    explicit = state.get("enabled") if isinstance(state.get("enabled"), dict) else {}
    for item in CATALOG:
        name = item["name"]
        if name in explicit:
            if not explicit[name]:
                names.add(name)
            else:
                names.discard(name)
        elif not item["enabled_by_default"] and name not in names:
            names.add(name)
    return names


def is_enabled(name: str) -> bool:
    return name not in disabled_names() and name in set(available_names())


def set_enabled(name: str, enabled: bool) -> None:
    if name not in set(available_names()):
        raise KeyError(name)
    state = _read_state()
    value = state.get("enabled")
    if not isinstance(value, dict):
        value = {}
    value[name] = bool(enabled)
    state["enabled"] = value
    _write_state(state)


def get_settings(name: str) -> dict:
    state = _read_state()
    value = (state.get("settings") or {}).get(name) if isinstance(state.get("settings"), dict) else None
    return dict(value) if isinstance(value, dict) else {}


def public_settings(name: str) -> dict:
    """给非管理员看的配置：密钥打码，但保留「是否已填」的信息。"""
    entry = catalog_entry(name)
    secret_keys = {f["key"] for f in (entry.get("settings_schema") or []) if f.get("secret")}
    result = {}
    for key, value in get_settings(name).items():
        if key in secret_keys and value:
            result[key] = "********"
        else:
            result[key] = value
    return result


def update_settings(name: str, values: dict) -> None:
    if not isinstance(values, dict):
        raise ValueError("配置必须是对象")
    entry = catalog_entry(name)
    allowed = {f["key"] for f in (entry.get("settings_schema") or [])}
    state = _read_state()
    settings = state.get("settings")
    if not isinstance(settings, dict):
        settings = {}
    current = dict(settings.get(name) or {})
    for key, value in values.items():
        if key not in allowed:
            continue
        text = "" if value is None else str(value)
        # 打码值表示「保留原值」
        if text == "********":
            continue
        if not text.strip():
            current.pop(key, None)
        else:
            current[key] = text
    if current:
        settings[name] = current
    else:
        settings.pop(name, None)
    state["settings"] = settings
    _write_state(state)


def get_overrides(name: str) -> dict:
    state = _read_state()
    value = (state.get("overrides") or {}).get(name) if isinstance(state.get("overrides"), dict) else None
    return dict(value) if isinstance(value, dict) else {}


def set_overrides(name: str, values: dict) -> None:
    """只允许改展示信息。能力由后端注册表决定，用户不可编辑。"""
    allowed = {"display_name", "description", "homepage"}
    state = _read_state()
    overrides = state.get("overrides")
    if not isinstance(overrides, dict):
        overrides = {}
    current = overrides.get(name) or {}
    # 清掉历史版本可能写入的能力覆盖，避免它继续影响调度
    current.pop("provides", None)
    for key in allowed:
        if key not in values:
            continue
        text = str(values[key] or "").strip()
        if text:
            current[key] = text
        else:
            current.pop(key, None)
    if current:
        overrides[name] = current
    else:
        overrides.pop(name, None)
    state["overrides"] = overrides
    _write_state(state)


_PROVIDES_RE = re.compile(r"^\s*__provides__\s*=\s*\[([^\]]*)\]", re.MULTILINE)


def _declared_capabilities(source: str | None) -> list[str]:
    """从刮削器源码里读 `__provides__ = [...]` 声明。

    自定义刮削器只有在源码里显式声明能力时才知道它走哪条路径；
    没声明的一律按「番号刮削」处理，保证旧自定义刮削器行为不变。
    """
    if not source:
        return []
    match = _PROVIDES_RE.search(source)
    if not match:
        return []
    return [item for item in re.findall(r"['\"]([a-z_]+)['\"]", match.group(1))
            if item in CAPABILITIES]


def catalog_entry(name: str) -> dict:
    base = CATALOG_BY_NAME.get(name)
    if base:
        entry = json.loads(json.dumps(base))  # 深拷贝，避免改动全局定义
    else:
        # 自定义刮削器：能力由源码里的 __provides__ 决定（默认按番号刮削）
        declared = _declared_capabilities(custom_source(name)) or ["movie_by_code"]
        entry = _def(name, name, "custom", "site",
                     provides=declared, fields=[],
                     description="用户自定义刮削器，源码保存在 data/crawlers/%s.py。" % name)
        entry["enabled_by_default"] = True
    override = get_overrides(name)
    for key in ("display_name", "description", "homepage"):
        if override.get(key):
            entry[key] = override[key]
    # provides 始终来自注册表 / 源码声明，不受 overrides 影响
    return entry


# 检测状态 —— 对齐 JavBoss 的细粒度枚举，前端逐条翻译。
STATUS_STATES: dict[str, str] = {
    "ok": "可用",
    "not_found": "未获取到测试数据",
    "invalid_response": "数据解析失败或不完整",
    "http_error": "HTTP 响应异常",
    "timeout": "连接超时",
    "dns_error": "域名解析失败",
    "tls_error": "证书验证失败",
    "network_error": "网络或代理连接失败",
    "request_error": "请求异常",
    "canceled": "已取消",
    "unknown": "未检测",
}

# HTTP 状态码的进一步细分（仅用于展示，state 仍是 http_error）。
HTTP_STATUS_HINTS: dict[int, str] = {
    401: "需要认证", 403: "访问被拒绝", 407: "代理需要认证", 429: "请求过于频繁",
}

_EMPTY_STATUS = {"state": "unknown", "message": "尚未检测", "checked_at": "",
                 "http_status": 0, "elapsed_ms": -1, "mode": ""}


def make_status(state: str, message: str = "", *, http_status: int = 0,
                elapsed_ms: int = -1, mode: str = "", checked_at: str = "") -> dict:
    """构造一条标准化状态记录。"""
    if state not in STATUS_STATES:
        state = "unknown"
    return {
        "state": state,
        "message": str(message or STATUS_STATES.get(state, "")),
        "http_status": int(http_status or 0),
        "elapsed_ms": int(elapsed_ms) if isinstance(elapsed_ms, (int, float)) else -1,
        "checked_at": checked_at or now_iso(),
        "mode": str(mode or ""),
    }


def status_from_error(exc: BaseException, *, http_status: int = 0, elapsed_ms: int = -1,
                      mode: str = "test") -> dict:
    """把检测过程中的异常归类成细粒度状态。"""
    name = exc.__class__.__name__
    text = str(exc) or name
    lowered = text.lower()
    # requests 异常族
    if name == "Timeout" or "timed out" in lowered or "timeout" in lowered:
        state = "timeout"
    elif name == "SSLError" or "certificate" in lowered or "ssl" in lowered:
        state = "tls_error"
    elif "nameresolutionerror" in lowered or "nodename nor servname" in lowered \
            or "getaddrinfo failed" in lowered or "name or service not known" in lowered:
        state = "dns_error"
    elif name in ("ConnectionError", "ProxyError") or "connection" in lowered \
            or "proxy" in lowered or "refused" in lowered:
        state = "network_error"
    elif http_status >= 400:
        state = "http_error"
    elif "not found" in lowered or "未找到" in text or "找不到" in text:
        state = "not_found"
    elif "json" in lowered or "decode" in lowered or "parse" in lowered or "解析" in text:
        state = "invalid_response"
    else:
        state = "request_error"
    if state == "http_error" and http_status in HTTP_STATUS_HINTS:
        text = f"{HTTP_STATUS_HINTS[http_status]}（HTTP {http_status}）"
    return make_status(state, text, http_status=http_status,
                       elapsed_ms=elapsed_ms, mode=mode)


def evaluate_result(data: dict, sample: str, capability: str) -> tuple[bool, str]:
    """判断一次检测是否算「可用」：必须真的解析出数据，且关键字段非空。

    只返回空壳响应、或把查询词原样当成标题返回的站点，都不算可用。
    """
    def filled(key):
        value = (data or {}).get(key)
        return bool(value) and value not in ("", [], {})

    if capability in ("actress_by_name", "actress_by_code"):
        name = str((data or {}).get("actress") or "").strip()
        if not name:
            return False, "未解析出演员姓名"
        return True, "演员资料解析正常"

    # movie_by_code 及其它
    title = str((data or {}).get("title") or "").strip()
    if not title:
        return False, "未解析出标题"
    if title.casefold() == str(sample or "").strip().casefold():
        return False, "返回的标题与查询词相同，可能是搜索页而非详情"
    if not (filled("cover") or filled("genre") or filled("actress")):
        return False, "只拿到标题，缺少封面 / 类型 / 演员"
    return True, "资料解析正常"


def catalog() -> list[dict]:
    """完整目录，附加运行态字段（enabled / settings / status / editable）。"""
    disabled = disabled_names()
    state = _read_state()
    statuses = state.get("status") if isinstance(state.get("status"), dict) else {}
    result = []
    for name in available_names():
        entry = catalog_entry(name)
        entry["enabled"] = name not in disabled
        entry["settings"] = get_settings(name)
        entry["status"] = statuses.get(name) or dict(_EMPTY_STATUS)
        entry["editable_source"] = entry["kind"] in ("plugin", "custom")
        entry["has_source"] = True
        result.append(entry)
    return result


# ---------------------------------------------------------------------------
# 5. 刮削路径推导
# ---------------------------------------------------------------------------

# JavSP 只做番号刮削：预设类型与刮削路径固定为 JAV，不再做能力推导。
PATHS: dict[str, dict] = {
    "jav": {"label": "JAV", "description": "按番号刮削；影片必须有番号"},
}

PRESET_KINDS = {
    "jav": {
        "label": "JAV",
        "description": "按番号刮削日本影片；使用完整 JavSP 整理流程（番号识别、分类、封面裁剪、文件整理）。",
    },
}


def preset_kind(preset: dict) -> str:
    """预设类型固定为 JAV。"""
    return "jav"


def resolve_path(preset_id: str) -> dict:
    """刮削路径固定为 jav，只回报该预设选了哪些刮削器。"""
    from .storage import get_preset

    preset = get_preset(preset_id or "default") or get_preset("default") or {}
    form = preset.get("form") if isinstance(preset.get("form"), dict) else {}
    crawler = form.get("crawler") if isinstance(form.get("crawler"), dict) else {}
    chosen = crawler.get("scrapers")
    names: list[str] = []
    if isinstance(chosen, list):
        names = [str(item).strip() for item in chosen if str(item).strip()]
    else:
        selection = crawler.get("selection")
        if isinstance(selection, dict):
            keys = ["normal"] + [key for key in selection if key != "normal"]
            for key in keys:
                items = selection.get(key)
                if isinstance(items, list):
                    names.extend(str(item).strip() for item in items if str(item).strip())
    disabled = disabled_names()
    names = [name for name in names if name not in disabled]
    available = set(available_names())
    warnings = ["刮削器 %s 不存在，将被忽略" % name for name in names if name not in available]
    if not names:
        warnings.append("该预设还没有选择刮削器")
    meta = PATHS["jav"]
    return {
        "path": "jav",
        "scrapers": names,
        "label": meta["label"],
        "description": meta["description"],
        "warnings": warnings,
    }


def status_of(name: str) -> dict:
    state = _read_state()
    statuses = state.get("status") if isinstance(state.get("status"), dict) else {}
    return statuses.get(name) or dict(_EMPTY_STATUS)


def all_statuses() -> dict:
    state = _read_state()
    statuses = state.get("status") if isinstance(state.get("status"), dict) else {}
    return dict(statuses)


def set_status(name: str, status: dict) -> None:
    set_statuses({name: status})


def set_statuses(updates: dict) -> None:
    state = _read_state()
    statuses = state.get("status")
    if not isinstance(statuses, dict):
        statuses = {}
    for name, value in updates.items():
        if not isinstance(value, dict):
            continue
        current = statuses.get(str(name)) or {}
        merged = {**current, **value}
        merged["state"] = merged.get("state") if merged.get("state") in STATUS_STATES else "unknown"
        statuses[str(name)] = make_status(
            merged["state"], merged.get("message", ""),
            http_status=merged.get("http_status", 0),
            elapsed_ms=merged.get("elapsed_ms", -1),
            mode=merged.get("mode", ""),
            checked_at=merged.get("checked_at", ""),
        )
    state["status"] = statuses
    _write_state(state)
