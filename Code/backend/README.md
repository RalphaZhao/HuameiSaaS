# 华美 SaaS 管理后台后端

运行环境为 Python 3.11 或更高版本。使用 PowerShell 从仓库根目录执行以下命令。

```powershell
Set-Location Code/backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m compileall app tests
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

仅启动应用时，可使用 `requirements.txt` 安装运行时依赖。设置环境变量 `HUAMEI_APP_NAME` 可覆盖 OpenAPI 中的应用名称。

服务启动后，在另一个终端执行以下命令。响应为 HTTP 200，正文为 `{"status":"ok"}`。健康检查独立于数据库，前端开发服务器通过 `/api/health` 转发该请求。

```powershell
curl.exe -i http://127.0.0.1:8000/health
```

## 平台认证与会话

第一批业务使用 MySQL 8.0。先准备独立数据库和数据库账号，再在部署环境中设置 `HUAMEI_MYSQL_URL`，格式为 `mysql://用户:密码@主机:3306/数据库`。连接地址中的特殊字符应按 URL 编码，连接凭据通过环境注入。MySQL 连接启用 TLS，远程主机校验证书和主机名。

在 `Code/backend` 执行迁移、创建平台账号及启动服务。

```powershell
.\.venv\Scripts\python.exe -m app.cli migrate
.\.venv\Scripts\python.exe -m app.cli create-platform-account --username 运维填写ASCII账号 --display-name 平台实施人员
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

创建账号时按提示输入 12 至 128 个字符的密码。自动化可使用 `--password-stdin` 从标准输入安全传入密码。首次迁移需要建表权限，应用运行账号需要读取平台账号以及读写会话、限流和审计表。成功登录时可能按当前 Argon2id 参数更新密码散列，因此运行账号还需更新平台账号表的 `password_hash` 列。

认证 Cookie 默认要求 HTTPS。仅在本地 HTTP 测试时设置 `HUAMEI_AUTH_COOKIE_SECURE=0`。写请求的来源由 `HUAMEI_AUTH_ORIGINS` 控制，多个来源使用逗号分隔，默认 `http://127.0.0.1:5173`。

集成测试会在目标库创建表、账号和几条会话及审计记录。请使用专用测试库，将其连接地址通过 `HUAMEI_TEST_MYSQL_URL` 注入后运行 `python -m unittest discover -s tests -v`。未指定测试库时，仅执行独立于 MySQL 的测试。
