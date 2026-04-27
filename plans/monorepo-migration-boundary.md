# OpenTower Monorepo Migration Boundary

## 1. 目标结构

统一项目目录使用新的仓库根：

```text
D:\Code\opentower\
  README.md
  .gitignore
  .env.example
  backend\
  frontend\
  docs\
  scripts\
```

`backend\` 和 `frontend\` 是功能边界；根目录只放跨端说明、统一脚本和共享文档，不承载业务代码。

## 2. 后端边界

后端迁移到 `backend\` 后，`backend\` 仍然是 Python 运行根。以下内容保留在后端边界内：

- `pyproject.toml`
- `requirements-dev.txt`
- `runtime\opentower_cli\`
- `opentower_cli\` 仓库根 shim
- `org\`
- `production\companies\`
- `production\rollout-control\`
- `tests\`
- `scripts\`
- `examples\`
- 后端专属文档

原因：`runtime\opentower_cli\cli.py` 和 `runtime\opentower_cli\api_server.py` 通过 `Path(__file__).resolve().parents[2]` 推导仓库运行根。迁移后它们应继续推导到 `backend\`，而不是统一项目根。

统一根脚本调用后端时，应进入 `backend\` 或显式传入后端根，例如：

```powershell
cd backend
python -m opentower_cli serve-api --host 127.0.0.1 --port 8765
```

## 3. 前端边界

前端迁移到 `frontend\` 后，`frontend\` 仍然是 Vite 应用根。以下内容保留在前端边界内：

- `package.json`
- `package-lock.json`
- `tsconfig.json`
- `vite.config.ts`
- `index.html`
- `src\`
- `public\The_Last_Relay_Click.opus`
- `public\fonts\NotoSansSC-VF.ttf`
- `.env.example`

前端与后端的契约保持不变：

- 前端开发代理：`/api` -> `http://127.0.0.1:8765`
- 前端 API base：`VITE_OPENTOWER_API_BASE=/api`
- 后端默认 API：`127.0.0.1:8765`
- 实例选择仍通过 `company_root` 查询参数或环境变量传入

## 4. 共享边界

以下内容适合迁到统一根：

- 项目级 `README.md`
- 项目级 `.gitignore`
- 项目级 `.env.example`
- 跨前后端文档，例如 `docs\前后端对接.md`
- 根级开发脚本，例如：
  - `scripts\dev-backend.ps1`
  - `scripts\dev-frontend.ps1`
  - `scripts\test-backend.ps1`
  - `scripts\build-frontend.ps1`
  - `scripts\check-all.ps1`

共享层只负责启动、说明和编排，不反向依赖前端或后端内部实现。

## 5. 不迁移内容

以下内容不进入统一项目的 Git 跟踪范围：

- `.git\`
- `node_modules\`
- `dist\`
- `.pytest_cache\`
- `__pycache__\`
- `.tmp-*`
- `.tmp_*`
- `.api-preview*.log`
- `.vite-preview*.log`
- `auth.json`
- `.codex`
- `.humanize\`
- `production\session-logs\`
- `production\session-state\`
- `production\session-outputs\`
- `production\session-transcripts\`
- `production\checkpoints\`
- `production\collaboration-kernel\`
- `production\memories\`
- `production\artifact-registry.json`

这些是依赖缓存、构建产物、运行态、认证态或本机工具态。迁移时只在磁盘上按需保留，不提交。

## 6. 清理候选

迁移过程中优先清理以下冗余结构，但必须先通过引用扫描和验证：

- 后端根目录旧静态前端：
  - `app.js`
  - `app-render.js`
  - `index.html`
  - `styles.css`
- 前端根目录截图产物：
  - `opentower-preview.png`
- 后端根目录 preview 空日志：
  - `.api-preview.err.log`
  - `.api-preview.out.log`
- 前端根目录 Vite preview 日志：
  - `.vite-preview.err.log`
  - `.vite-preview.out.log`

当前扫描结果显示旧静态前端文件只在自身之间互相引用；它们可以在 Vite 前端迁移成功、构建通过后删除。

## 7. 验证门槛

每个迁移阶段至少通过以下验证：

- 后端：`python3 -m pytest -q tests`
- 前端：`npm run build`
- 前后端契约：前端仍通过 `/api/company`、`/api/agents`、`/api/overview` 访问后端
- Git 状态：每阶段提交前工作区只包含该阶段相关改动

## 8. 提交分界

建议按以下顺序提交，避免不可审的大提交：

1. `docs: define monorepo migration boundary`
2. `chore: create monorepo layout`
3. `chore: migrate backend into backend app`
4. `chore: migrate frontend into frontend app`
5. `chore: remove generated and obsolete artifacts`
6. `chore: add root scripts and docs`
7. `chore: finalize monorepo consolidation`
