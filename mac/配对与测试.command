#!/bin/bash
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
echo '请在本机输入 Gadget SDK Token，随后在手机上配对。完成后将向 Muse 发送一条测试题。'
echo '请在对应的 Muse 侧边对话回复 A 或 B，可加说明。'
./muse demo
