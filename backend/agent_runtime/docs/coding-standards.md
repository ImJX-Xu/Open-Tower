# Coding Standards

- CLI 入口必须幂等，错误输出要有可执行修复建议。
- 配置文件优先使用 YAML，禁止硬编码部门结构。
- 调度日志必须写入 `production/session-logs/`。
- 新增 skill 时，必须同步更新 `org/skills.yaml`。
- 测试必须覆盖：配置加载、调度分发、模型网关、公司总管、代码工具边界与实时事件。
