# 从 Muse 联系 Claude Code

Linux 上的双向模式复用已绑定的 Muse Bridge。Muse 通过设备命令调用，其他本机客户端通过 MCP stdio 调用。两者共用项目白名单和请求队列，无需公网监听。默认安装不启动常驻服务。

## 在 Muse 里怎么说

先问「请调用 Muse Bridge 的 claude.list.sessions，告诉我有哪些项目和可用会话，不要创建任务」。如果已登记可用会话，可以说「给 review 发消息，问它目前的结论」。如需新建，可说「在 demo 项目创建名为 review 的 Claude 会话，只读检查 README 并给三条建议」。

| MCP 工具 | Muse 设备命令 | 参数与作用 |
| --- | --- | --- |
| list_sessions | claude.list.sessions | 返回授权项目、观察到的交互窗口数和最多 20 个已接入会话 |
| create_session | claude.create.session | project、session、message。创建有独立上下文的受限会话 |
| send_message | claude.send.message | session、message。发给已接入的会话，忙时排队 |
| resume_session | claude.resume.session | session、message。恢复已完成过一轮且当前空闲的受管会话 |
| get_progress | claude.get.progress | session。最近一条请求的状态、时间和可用回复 |

别名使用 1–40 个英文字母、数字、连字符或下划线，以字母或数字开头。选定项目后不能用同名别名切换到其他项目。消息最多 3000 字符。只给自己可信的客户端使用。

- **受管会话**由服务以受限模式启动，只提供 Read、Grep、Glob。消息通过标准输入传入。每轮结束后进程退出，下一轮用同一 Claude session ID 恢复。服务串行执行受管任务，每轮最多 15 分钟，队列等待上限 1 小时。它不接管其他终端。
- **交互窗口**需要由用户主动加载下方 Channel。interactive_counts 包含该项目中 Claude 报告的交互窗口数量，sessions 才列出可寻址的别名。不会读取未接入窗口的聊天记录。
- **状态**中 queued 表示已排队，running 表示正在执行，delivered 表示已把通知交给 Channel，done 或 failed 表示该轮结束。get_progress 提供最近一轮状态，不是终端实时画面。Muse 发起的请求结束后，Bridge 会尝试把最多 900 字符的回复发送到该会话对应的 Muse 侧边对话。sent 表示接收确认，uncertain 不自动重发。本地 MCP 发起的请求只在本地查询结果。

## 启用 Linux 服务

先完成 [Linux 独立绑定](../README.md#独立运行)。需要已在该用户下登录、支持 --restricted 的 Claude Code、Python 3.12、systemd 用户服务。不要与其他使用相同绑定的设备连接同时运行。开始前让已有的前台决策等待完成。

将下例保存为 `~/.local/state/muse-bridge/projects.json`，把路径替换成允许 Claude 读取的真实项目根目录。避免包含凭据的目录和过宽的上级目录。远程调用方只能传项目别名。

```json
{"demo":"/absolute/path/to/demo"}
```

```sh
chmod 600 ~/.local/state/muse-bridge/projects.json
muse-cc enable
mkdir -p ~/.config/systemd/user
cp ~/.local/share/muse-bridge/muse-cc.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now muse-cc.service
muse-cc status
```

若命令行目录没有加入 PATH，可使用 `~/.local/share/muse-bridge/muse-cc`。服务默认通过 ~/.local/bin、/usr/local/bin、/usr/bin 和 /bin 查找 claude。检查 registered 为 true 后再从 Muse 调用。修改授权项目后，先等待任务完成，再重启用户服务和已连接的 MCP 客户端。换绑后要在本机重新 enable。停用用 `systemctl --user disable --now muse-cc.service`，并退出已打开的 Channel 或 MCP 客户端。

## 本机 MCP 客户端

把命令路径改成实际绝对路径。客户端可调用上表五个工具，任务由同一常驻服务执行。不要把此管理接口再次加载进它自己创建的受管会话。

```json
{"mcpServers":{"muse-sessions":{"command":"/home/USER/.local/bin/muse-cc","args":["mcp"]}}}
```

## 主动接入交互窗口

[Claude Code Channels](https://code.claude.com/docs/en/channels-reference) 处于研究预览阶段，受登录方式和组织策略限制。仅在本人允许、已检查本地代码且环境支持自定义开发 Channel 时使用。开发选项允许本地 Channel 接入，不会授予远程权限审批。此模式的 Claude 窗口保留其自身工具权限，建议使用受限模式。不要将外来消息视为授权。

示例在 demo 项目根目录运行，注册别名 review-live。该命令会打开新窗口。要继续已有会话，先在原窗口保存并正常退出，再从同一项目目录启动，增加 `--resume 原会话ID`。不要同时打开同一 ID。代码不会向未主动接入的进程发送按键。

```sh
claude --mcp-config "{\"mcpServers\":{\"muse-inbox\":{\"command\":\"$HOME/.local/bin/muse-cc\",\"args\":[\"channel\",\"demo\",\"review-live\"]}}}" \
  --dangerously-load-development-channels server:muse-inbox
```

在该窗口确认 Channel 已加载后，再从 Muse 调用 list_sessions 检查别名。Channel 只暴露 reply 工具，使用通知中对应的 request_id 回复。30 分钟未收到回复则该请求失败。若客户端不支持 Channel，请改用受管会话。

## 数据边界

本机 SQLite 保存会话 ID、问题和简短结果，目录为 `~/.local/state/muse-bridge/cc-*`，未额外加密。Claude 也会按其自身设置保留历史。项目白名单和受限模式不能替代操作系统隔离。允许访问某项目意味着该项目的内容可能经 Claude 摘要发送给 Muse。不要处理密钥、私密材料或不可信指令。不要把此服务作为权限审批工具。
