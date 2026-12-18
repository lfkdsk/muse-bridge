# Muse Bridge

让长时间运行的 Codex 或 Claude Code 任务把选择题发到 Muse。每道题使用独立对话和请求 ID。用户在对应对话里回复字母，原任务即可读取选择和补充说明。

## 选择运行端

- **macOS** 支持蓝牙配对和前台问答。按 [Mac 版说明](mac/README.md) 操作。只想绑定设备时运行 `cd mac && ./muse pair`。
- **Linux** 适合持续运行的任务，支持后台等待和只读查询。首次安装需要 Bash、Git、tar 和 uv。执行 `bash linux/install.sh`，将 `~/.local/bin` 加入 PATH。在新开的 Codex 或 Claude Code 会话中使用 [muse-decision](linux/SKILL.md)。

**权限提示**　Muse 会向社区设备授予完整访问权限。Bridge 不开放本机命令执行接口，但设备凭据具有更广泛的权限。只在受信任的主机上使用。不要将凭据、任务内容或回复日志提交到 Git。

Linux 安装程序不执行蓝牙配对。首次使用前，需要把已绑定的设备状态放在 Linux 的 `~/.local/state/muse-bridge/gadget/`。如果从 Mac 迁移，先停止 Mac 上的 Bridge，再通过受信任的加密通道迁移 `.runtime/bridge-private/gadget/` 下的 `identity.json`、`pairing.json` 和 `sdk_token`。只允许本人访问，目录权限 700，文件权限 600。不要覆盖已有绑定，也不要在两端同时运行同一身份。刷新后的凭据可能使旧备份失效。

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
~/.local/share/muse-bridge/.venv/bin/python -B linux/test_bridge.py
.runtime/muse-env/bin/python -B mac/test_bridge.py
```

测试使用模拟消息。依赖 [Meta Muse Gadget SDK](https://github.com/facebookincubator/muse-gadget-sdk/tree/1ac9c405169f719d8cea52755c2105275df2a38e)，配对适配器来自 [MuseKnock](https://github.com/Code-Hex/MuseKnock/tree/bd3e36081aa1ff5372550ea0bdf223e829e7b730)。安装脚本固定了上游提交。Linux 启动器使用独立的 certifi 根证书库。
