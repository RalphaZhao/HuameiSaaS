# 华美 SaaS 管理后台

使用 Node.js 20 或更新版本。在 `Code/frontend` 执行以下命令。

```powershell
npm.cmd ci
npm.cmd run build
npm.cmd run dev
```

打开 http://127.0.0.1:5173。点击「系统状态」下的「服务健康」，再点击「检查服务」。后端启动后，也可直接请求 http://127.0.0.1:5173/api/health。

开发服务器会将 `/api` 请求转发到 `http://127.0.0.1:8000`，并移除路径中的 `/api` 前缀。可以在 `.env.local` 中设置 `BACKEND_PROXY_TARGET` 并重启开发服务器以调整代理目标。静态部署时需要由宿主配置相同的代理与 SPA 路由回退。
