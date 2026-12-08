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
