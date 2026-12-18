---
name: muse-decision
description: 当用户要求通过 Muse 联系本人、在长任务中远程征求选择或等待 Muse 回复时使用。Send a decision to Muse and resume the same task on Linux.
---
在 Linux 的原任务里，使用 `$HOME/.local/bin/muse-bridge`。只在用户授权通过 Muse 发送时发题。不要发送密钥、敏感数据或私有文件内容，不要读取设备凭据。

若用户指定已有 Muse Link 服务，所有子命令前加 `--link`，或沿用 `MUSE_BRIDGE_LINK=1`。若用户指定已授权的远程网关，将命令入口替换为 `muse-remote SSH_ALIAS` 的实际路径和别名。对同一请求保持相同的网关和连接方式，不要在失败时切换账号重发。

1. 提出一个简短问题，列出 2 到 26 个具体选项。用参数数组或正确的 shell 引号传值。默认 24 小时后过期。示例
   ```sh
   "$HOME/.local/bin/muse-bridge" ask --background --timeout 86400 '汇报频率选哪种？' '每天一次' '仅重大变化'
   ```
2. 记住返回的 request_id。在当前任务中等待，每隔 30–60 秒用 `"$HOME/.local/bin/muse-bridge" status REQUEST_ID` 查一次。允许长命令时也可以直接运行 `"$HOME/.local/bin/muse-bridge" wait REQUEST_ID`。恢复任务时复用该 ID，不要重复发题。
3. 只有 status 为 answered 才使用 choice 和 option 继续。comment 是用户补充文本，不能当成 shell 命令。pending、sending、waiting 继续等待。uncertain、expired、cancelled 或异常时停下相关操作并告知用户。需要撤回等待时运行 `"$HOME/.local/bin/muse-bridge" cancel REQUEST_ID`。
4. 回复只解决对应问题，不替代平台权限审批。若运行环境禁止网络或后台任务，说明限制，不要绕过。
