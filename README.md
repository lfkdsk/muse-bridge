# Muse Bridge

让长时间运行的 Codex 或 Claude Code 任务把选择题发到 Muse。每道题使用独立对话和请求 ID。用户在对应对话里回复字母，原任务即可读取选择和补充说明。

Bridge 会请求 Muse 显示可点击的单选卡片。若客户端只显示文字，可在原对话回复选项字母。

**从 Muse 主动联系 Claude Code**　Linux 支持可选的[双向服务和五个会话工具](docs/muse-to-claude.md)，可查询、创建、恢复会话，向已接入的 Claude Code 发消息并查看进度。

**已经安装？** 参阅 [Claude Code 使用说明](docs/claude-code.md) 或 [Codex / Claude Code 技能](linux/SKILL.md)。

## 选择运行端

- **macOS** 支持蓝牙配对和前台问答。按 [Mac 版说明](mac/README.md) 操作。只想绑定设备时运行 `cd mac && ./muse pair`。
- **Linux** 适合持续运行的任务，支持后台等待和只读查询。首次安装需要 Bash、Git、tar 和 uv。执行 `bash linux/install.sh`，将 `~/.local/bin` 加入 PATH。在新开的 Codex 或 Claude Code 会话中使用 [muse-decision](linux/SKILL.md)。

**权限提示**　Muse 会向社区设备授予完整访问权限。Bridge 不开放本机命令执行接口，但设备凭据具有更广泛的权限。只在受信任的主机上使用。不要将凭据、任务内容或回复日志提交到 Git。

## Linux 连接方式

### 复用现有 Muse Link

如果 Linux 上已有配对并运行的 [musegadget 服务](https://github.com/facebookincubator/muse-gadget-sdk/blob/main/linux/README.md)，可以通过官方本地聊天接口发题。需要服务支持 `subscribe_chat`，并且当前用户有权限访问它的 Unix 套接字。无需另存设备凭据，也不会启动第二个设备连接。

```sh
muse-bridge --link ask --background '先验证哪个端？' 'iOS' 'Android'
muse-bridge --link status REQUEST_ID
muse-bridge --link wait REQUEST_ID
```

默认路径为 `/run/musegadget/musegadget.sock`。可设置 `MUSEGADGET_SOCKET` 为服务的绝对套接字路径。若要让当前终端启动的 Agent 一直走 Link，设置 `export MUSE_BRIDGE_LINK=1`。同一请求的后续操作需要保留相同的模式和路径。路径标识连接，请勿在仍有等待任务时切换该服务的账号。请勿向不受信任的用户开放套接字。Link 模式复用服务已配置的权限，不改变其设备命令配置。

### 通过 SSH 调用已配对的网关

有一台已运行 Linux Bridge 的机器时，其他电脑只需要 Python 3.8+、OpenSSH 和已验证的 SSH 主机别名。以下命令从仓库根目录运行，将 `my-gateway` 换成你自己的别名。网关须已安装 `~/.local/bin/muse-bridge`，并使用兼容 POSIX 的登录 shell。

```sh
./linux/muse-remote my-gateway ask --background '先验证哪个端？' 'iOS' 'Android'
./linux/muse-remote my-gateway status REQUEST_ID
```

网关若使用上面的 Link 模式，在主机别名后、子命令前加 `--link`。客户端不会复制凭据或新开监听端口。SSH 必须已经能以非交互方式连接，且网关要允许后台任务在断开 SSH 后继续运行。其他已配对设备需要提供兼容的服务或 CLI，无法只凭设备名称连接。

### 独立运行

Linux 安装程序不执行蓝牙配对。仅独立模式需要把已绑定的设备状态放在 Linux 的 `~/.local/state/muse-bridge/gadget/`。如果从 Mac 迁移，先停止 Mac 上的 Bridge，再通过受信任的加密通道迁移 `.runtime/bridge-private/gadget/` 下的 `identity.json`、`pairing.json` 和 `sdk_token`。只允许本人访问，目录权限 700，文件权限 600。不要覆盖已有绑定，也不要在两端同时运行同一身份。刷新后的凭据可能使旧备份失效。

## 从原任务发起决策

可以直接对 Agent 说「使用 muse-decision 遇到需要我选择的方案时通过 Muse 问我，收到答复后在当前任务继续。」

```sh
muse-bridge ask --background --timeout 86400 '先验证哪个端？' 'iOS' 'Android'
muse-bridge status REQUEST_ID
muse-bridge wait REQUEST_ID
muse-bridge cancel REQUEST_ID
```

将 REQUEST_ID 替换为发题返回的 ID。默认超时为 24 小时。去掉 `--background` 可前台等待。Mac 使用 `./muse` 替换 `muse-bridge`，只支持前台等待。

| 状态 | 含义 |
| --- | --- |
| pending / sending / waiting | 正在连接、发送或等待答复。用 status 查询，避免重复发送 |
| answered | 按 choice 和 option 继续。comment 仅作补充意见 |
| uncertain | 无法确认是否送达，先检查原对话 |
| expired / cancelled | 已过期或取消，停止相关操作 |

只有正在运行的等待进程能接收新消息。中断后用同一个 ID 执行 wait，断线期间的回复可能需要重发。Bridge 不会重启退出的 Agent，也不代替平台审批。请勿将回复作为命令执行。

## 测试与依赖

```sh
~/.local/share/muse-bridge/.venv/bin/python -B -m unittest discover -s ~/.local/share/muse-bridge -p 'test_*.py'
.runtime/muse-env/bin/python -B mac/test_bridge.py
```

测试使用模拟消息。依赖 [Meta Muse Gadget SDK](https://github.com/facebookincubator/muse-gadget-sdk/tree/1ac9c405169f719d8cea52755c2105275df2a38e)，配对适配器来自 [MuseKnock](https://github.com/Code-Hex/MuseKnock/tree/bd3e36081aa1ff5372550ea0bdf223e829e7b730)。安装脚本固定了上游提交。Linux 启动器使用独立的 certifi 根证书库。

## 许可与服务条款

本项目是独立社区项目，与 Meta 无隶属关系，未获 Meta 背书。源码采用 [Apache-2.0](LICENSE)，第三方组件见 [第三方声明](THIRD_PARTY_NOTICES.md)。

访问 Muse 还须遵守 [Muse Gadget SDK Token 条款](https://gadgets.muse.ai/sdk-terms)。请使用自己的账号和 Token，仅用于个人非商业用途。不要发布 Token、设备绑定或包含凭据的安装包。
