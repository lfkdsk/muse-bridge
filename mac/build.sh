#!/bin/bash
set -eu
cd "$(dirname "$0")"
umask 077
work=../.runtime
bundle="$work/MuseRadio.app/Contents"
mkdir -p "$bundle/MacOS"
cat > "$bundle/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>org.lfkdsk.musebridge.radio</string>
<key>CFBundleName</key><string>Muse Bridge</string>
<key>CFBundleExecutable</key><string>Radio</string>
<key>CFBundleVersion</key><string>1</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>LSUIElement</key><true/>
<key>NSBluetoothAlwaysUsageDescription</key><string>通过蓝牙与手机上的 Muse 配对，接收任务选择。</string>
</dict></plist>
PLIST
swiftc Radio.swift -o "$bundle/MacOS/Radio"
codesign --force -s - "$work/MuseRadio.app"
if ! "$work/muse-env/bin/python" -c "from musegadget import service" 2>/dev/null; then
  python3 -m venv "$work/muse-env"
  "$work/muse-env/bin/pip" install 'musegadget @ git+https://github.com/facebookincubator/muse-gadget-sdk.git@1ac9c405169f719d8cea52755c2105275df2a38e#subdirectory=linux'
fi
if [[ ! -f "$work/knock/scripts/press_pairing.py" ]]; then
  mkdir -p "$work/knock/scripts"
  curl -fsSL https://raw.githubusercontent.com/Code-Hex/MuseKnock/bd3e36081aa1ff5372550ea0bdf223e829e7b730/scripts/press_pairing.py -o "$work/knock/scripts/press_pairing.py"
fi
"$work/muse-env/bin/python" -m pip install "python-socks==3.2.2"
