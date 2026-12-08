import os
from pathlib import Path
from urllib.parse import unquote, urlsplit

from app.config import Settings


PRODUCTION_ENVIRONMENTS = {"production"}


def production_findings(settings: Settings, *, force: bool = False) -> list[str]:
    findings: list[str] = []
    if settings.environment not in {"development", "test", "production"}:
        findings.append("HUAMEI_ENV 必须为 development、test 或 production")
    if settings.environment not in PRODUCTION_ENVIRONMENTS and not force:
        return findings
    if settings.demo_mode:
        findings.append("生产环境禁止启用 demo 模式")
    if settings.fixed_credentials_enabled:
        findings.append("生产环境禁止固定凭据")
    if settings.sample_restore_enabled:
        findings.append("生产环境禁止示例数据恢复")
    if not settings.auth_cookie_secure:
        findings.append("生产环境必须启用 Secure Cookie")
    for origin in settings.allowed_auth_origins:
        parsed = urlsplit(origin)
        if parsed.scheme != "https":
            findings.append("生产环境认证来源必须全部使用 HTTPS")
            break
    if settings.mysql_url is None:
        findings.append("生产环境必须配置 MySQL")
    else:
        parsed = urlsplit(settings.mysql_url.get_secret_value())
        username = unquote(parsed.username or "")
        if not username or username.lower() == "root":
            findings.append("生产环境数据库账号不能为 root")
    if settings.invitation_delivery_provider == "controlled" and settings.invitation_outbox_key is None:
        findings.append("controlled 邀请投递必须配置 outbox 密钥")
    export_dir = settings.export_dir
    if not export_dir:
        findings.append("生产环境必须配置私有导出目录")
    else:
        root = Path(export_dir).expanduser().resolve()
        if root == Path(root.anchor):
            findings.append("导出目录不能为文件系统根目录")
        if not root.exists() or not root.is_dir():
            findings.append("导出目录必须存在且为目录")
        else:
            try:
                probe = root / ".huamei-write-probe"
                probe.write_text("probe", encoding="utf-8")
                probe.unlink()
            except OSError:
                findings.append("导出目录必须可写")
            workspace = Path.cwd().resolve()
            if root == workspace or workspace in root.parents:
                findings.append("导出目录不能位于应用工作区")
        if os.name != "nt":
            mode = root.stat().st_mode & 0o777
            if mode & 0o077:
                findings.append("导出目录不得允许其他用户访问")
    return findings


def validate_production(settings: Settings, *, strict: bool = False) -> None:
    if settings.environment not in PRODUCTION_ENVIRONMENTS and not strict:
        return
    findings = production_findings(settings, force=strict)
    if findings:
        raise ValueError("；".join(findings))
