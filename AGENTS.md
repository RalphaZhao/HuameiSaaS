# 管理后台 - 主 Agent 协调规范

文章来源：https://blog.csdn.net/xingxiliang/article/details/162642111
启动这个流程示例
一个典型任务可以这样发给主 Agent：
根据 AGENTS.md 的流程，首批验证前后端基本骨架，通过后按 docs/SaaSV1.md 的一期 V1 需求分批开发。

要求：
1. 先 spawn Planner 输出骨架规划；具体业务任务再输出数据库设计和 API 契约。
2. 再并行 spawn Frontend 和 Backend。
3. 完成后 spawn Reviewer 做质量审查。
4. 有 P1/P2 问题就回派对应 Agent 修。
5. 最后由主 Agent 做集成验证。

## 1. 任务分发原则

- `Code/frontend` 下的代码由 Frontend 子 Agent 修改，主 Agent 必须分派给该角色。
- `Code/backend` 下的代码由 Backend 子 Agent 修改，主 Agent 必须分派给该角色。
- 主 Agent 的职责是：协调流程、集成验证、修复配置文件、修复不归属于任何子 Agent 的问题
- 违反此原则视为流程违规

## 2. 质量门禁与自动修复循环

### 2.1 循环流程

```
Planner (出规划) -> Frontend + Backend (并行开发)
  -> Reviewer (质量审查)
    -> 如果存在 P1/P2 问题
      -> 对应子 Agent 修复 (Frontend 修前端问题，Backend 修后端问题)
      -> Reviewer 重新审查
      -> 重复直到 P1 清零、P2 ≤ 2 或达到最大循环次数
    -> 通过后进入集成验证
    -> 集成验证 (主 Agent 执行)
      -> 启动前后端服务、联调测试、检查核心流程
      -> 如果发现集成问题 -> 回退给对应子 Agent 修复 -> 回到 Reviewer
    -> 通过后结束
```

### 2.2 回退规则

- **P1 问题**：必须修复，阻塞发布
- **P2 问题**：建议修复，同一模块循环上限 3 次后自动降级为建议项
- **P3 问题**：记录到待办清单，不阻塞当前循环
- Frontend 子 Agent 修复时只修改 `Code/frontend`，Backend 子 Agent 修复时只修改 `Code/backend`。
- 修复完成后必须注明修改的文件列表，方便 Reviewer 增量审查

### 2.3 集成验证

代码审查通过后，由主 Agent 执行集成验证，检查以下内容：

- 前后端启动是否正常 (端口、数据库连接、编译)
- 前后端联调是否正常 (API 代理、CORS、路由)
- 骨架阶段：`GET /health`、前端 `/api` 代理、编译和启动是否正常
- 业务阶段：按对应契约验证登录、列表加载、数据提交及数据库兼容性
- 部署配置是否正确 (vite.config.ts 代理、后端配置和环境变量)

集成验证发现的问题按同等级别回退到修复循环中处理。

### 2.4 人工介入条件

- 同一问题反复出现 3 次仍未解决 -> 标记为需人工介入，跳出循环
- 跨模块/跨目录的架构问题 -> 通知主 Agent 人工决策
- 集成验证发现的环境/配置问题，子 Agent 无法独立解决 -> 主 Agent 人工处理

## 3. 编码规范 (所有子 Agent 必须遵守)

### 3.1 中文字符编码

- 所有源码文件（.tsx、.ts、.js、.css、.html、.py、.yaml 等）中的中文文本**必须保存为实际 UTF-8 中文字符**，禁止使用 Unicode 转义序列 (\uXXXX)
- 写入文件时，必须确保非 ASCII 字符原样保持，不被转义为 \uXXXX 序列
- 所有文件必须使用 UTF-8 编码，不含 BOM

### 3.2 文本用于界面展示

模板和组件中的中文文本（label、placeholder、message 等）必须是可读的中文字符，而非编码后的转义序列。示例：

```tsx
// 正确
<input aria-label="部门名称" placeholder="请输入部门名称" />

// 错误
<input aria-label="\u90e8\u95e8\u540d\u79f0" placeholder="\u8bf7\u8f93\u5165\u90e8\u95e8\u540d\u79f0" />
```

## 4. Git 提交流程规范

### 4.1 分支策略

```
main            <- 稳定可发布版本，仅通过 PR 合入
  └── develop   <- 开发主线，集成验证通过后合入 main
       ├── feat/模块名-功能名  <- Frontend / Backend Agent 的工作分支
       ├── fix/模块名-问题描述  <- 修复分支
       └── review/模块名       <- Reviewer 审查反馈后的修复分支
```

### 4.2 Commit Message 规范

所有子 Agent 提交代码时，必须使用以下格式：

```
<type>(<scope>): <简要描述>

[可选的详细说明]

[可选的关联信息]
```

**type 取值：**

| type | 说明 |
|----------|------------------------------|
| feat | 新功能 |
| fix | 修复 Bug |
| refactor | 重构（不影响功能） |
| docs | 文档变更 |
| style | 格式调整（不影响逻辑） |
| test | 添加或修改测试 |
| chore | 构建/工具/依赖变更 |
| schema | 数据库表结构变更 |

**scope 取值：**

- `frontend` — 前端代码变更
- `backend` — 后端代码变更
- `planner` — 规划文档变更
- `config` — 配置文件变更
- `db` — 数据库相关变更

**示例：**

```
feat(backend): 实现员工管理 CRUD 接口

- 新增 Handler/Service/Repository 三层代码
- 包含分页查询、创建、更新、删除接口
- 使用 Pydantic 进行参数校验

关联规划文档: docs/plan-employee.md
```

### 4.3 提交时机与粒度

- **一个原子任务对应一个 commit**：每个子 Agent 完成 Planner 拆解的一个原子任务后，立即提交
- **禁止巨型提交**：单次 commit 不得超过 500 行变更（不含自动生成文件），超出时必须拆分
- **提交前自检**：
  - Frontend Agent：确保 `npm run build` 无报错
  - Backend Agent：确保 Python 测试和 `python -m compileall app tests` 无报错
  - 所有 Agent：确保无 \uXXXX Unicode 转义残留

### 4.4 主 Agent 集成提交流程

```
1. 子 Agent 在各自的 feat/ 分支上完成开发并提交
2. Reviewer 审查通过后，主 Agent 将 feat/ 分支合并到 develop
3. 主 Agent 在 develop 上执行集成验证
4. 集成验证通过后，打一个语义化版本 Tag (如 v0.1.0)
5. 通过 PR 将 develop 合并到 main
```

### 4.5 回退机制

- 集成验证失败时，主 Agent 使用 `git revert` 回退问题 commit（不使用 `git reset --hard`，保留历史）
- 每个通过集成验证的节点，主 Agent 必须打 Tag：`release/YYYY-MM-DD-序号`
- 紧急回退：`git checkout <最近一个 release Tag>` 即可恢复到上一个可用版本

## 5. 技术栈与 V1 交付阶段

- 首批检查现有前后端骨架，按需补齐并完成集成验证。首批范围限于骨架交付物。
- 前端采用 React + TypeScript（TSX），保留旧工程的管理后台基本布局要求，包括两级菜单、标签页和可折叠侧栏；不生成 Vue 文件。
- 后端采用 Python + FastAPI，提供应用入口、配置加载和健康检查；不生成 Go 代码。
- 骨架应能安装依赖、编译或启动，并完成前端代理到后端健康接口的联通验证。骨架验收通过后，根据明确的 V1 业务任务分批开发。Planner 依据 `docs/SaaSV1.md` 规划各批范围和验收标准。
- 骨架阶段由 Planner 确定前后端端口、API 路径与代理映射、健康接口、目录和验收命令；不得要求 MySQL 表或业务 API。具体业务任务到来后，再由 Planner 设计 MySQL 表和业务 API 契约。
- 骨架阶段的 Frontend、Backend 和 Reviewer 只实现或审查上述交付物；不以登录、业务列表、业务数据提交作为验收条件。
