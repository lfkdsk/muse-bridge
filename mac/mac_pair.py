"""Use Meta's setup controller with a macOS CoreBluetooth packet transport."""
import base64
from pathlib import Path
import os
import sys
import threading
import subprocess
import time
import types
from musegadget import config, identity, pair
from musegadget.ble_setup import BluetoothUnavailable, SetupController

WORK = Path(__file__).resolve().parents[1] / ".runtime"
RADIO = WORK / "MuseRadio.app/Contents/MacOS/Radio"
os.environ[config.STATE_DIR_ENV] = str(WORK / "bridge-private" / "gadget")
os.umask(0o077)

class ConfirmSetup(SetupController):
    network_name = "Use current connection"
    token_only = os.environ.get("MUSE_BRIDGE_SETUP", "token-only") == "token-only"

    def device_info(self):
        if not self.token_only:
            return {**super().device_info(), "wifi":"required", "mgcommands":1}
        # Token-only devices omit the Linux Wi-Fi readiness hint.
        info = super().device_info()
        info.pop("network_ready", None)
        return {**info, "wifi":"none","mgcommands":1}

    def send_status(self,status,generation=0):
        print('配对阶段',status,flush=True)
        super().send_status(status,generation)

    def _handle_wifi_scan(self):
        if not self.token_only:
            print("手机请求选择已有网络",flush=True)
            networks = [{"ssid":self.network_name,"rssi":-40,"secure":False}] if self._network.cached_online() else []
            return self.send_encrypted_json({"type":"wifi_scan_result","networks":networks})
        self.send_status("error_wifi_unsupported")

    def _handle_provision(self, command):
        print('收到设备授权请求',flush=True)
        if not self.token_only and not command.get("password"):
            return super()._handle_provision({**command, "ssid":command.get("ssid",""), "password":""})
        if command.get('ssid') or command.get('password'):
            self.send_status("error_wifi_unsupported")
            return
        super()._handle_provision({**command,'ssid':'','password':''})

    def _run_provision(self,credentials,generation):
        if not self.token_only:
            return super()._run_provision(credentials,generation)
        from musegadget.ble_setup import ProvisionFailed
        try:
            self._provision(credentials,lambda save:self._pairing.commit_provisioning(generation,save))
            self.send_status('auth_ok',generation)
            self._on_complete()
        except ProvisionFailed as error:
            self.send_status(error.status,generation)
        finally:
            with self._state_lock:
                self._provisioning=False


    def _handle_client_finished(self, command):
        generation = self._pairing.handle_client_finished(command)
        if not generation:
            self.send_status("error_pairing_decrypt")
            self._transport.disconnect(.3)
            return
        self.send_status('confirm_required',generation)
        print('等待 Mac 端确认',flush=True)
        question = """display dialog "配对会授予此 Mac 上的设备凭据对相应 Muse 的完全访问权限，包括消息、文件、批准操作和浏览器。仅在你本人发起配对且接受完整授权时点允许。" buttons {"拒绝","允许"} default button "拒绝" cancel button "拒绝" with title "Muse Bridge" giving up after 25
if gave up of result then return "timeout"
return "ok" """
        approval = subprocess.run(['osascript','-e',question],capture_output=True,text=True)
        if not self._pairing.is_current(generation):
            return
        if approval.returncode != 0 or approval.stdout.strip() != 'ok':
            self.on_disconnect()
            self._transport.disconnect(.1)
            return
        if self._pairing.press(generation):
            self.send_status('pairing_confirmed',generation)

class Radio:
    def __init__(self, name, on_write, on_disconnect):
        self.name, self.receive, self.reset = name, on_write, on_disconnect
        self.size = 23
        self.lock = threading.Lock()
        self.proc = None

    def open(self):
        self.proc = subprocess.Popen([RADIO, self.name], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, text=True, bufsize=1)
        if self.proc.stdout.readline().strip() != "ready":
            self.stop()
            raise BluetoothUnavailable("请检查蓝牙和系统设置中的蓝牙权限。")

    def run(self):
        for line in self.proc.stdout:
            tag, _, value = line.strip().partition(' ')
            if tag == 'status':
                print(time.strftime('%T'),'蓝牙事件',value,flush=True)
            if tag == 'rx':
                print('收到手机数据包',flush=True)
                self.receive(base64.b64decode(value))
            elif tag == 'mtu':
                print('手机已连接并订阅设备。',flush=True)
                self.size = int(value)
                print("通知上限",self.size-3,flush=True)
            elif tag == 'reset':
                print('连接已断开，等待重连。',flush=True)
                self.reset()

    def mtu(self):
        return self.size

    def write(self, line):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.proc.stdin.write(line+'\n')
                self.proc.stdin.flush()

    def send_packets(self, packets):
        print("发送配对响应，分包数",len(packets),flush=True)
        for packet in packets:
            self.write(base64.b64encode(packet).decode('ascii'))
            time.sleep(.05)

    def disconnect(self, delay):
        threading.Timer(delay, self.write, args=('reset',)).start()

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=4)

def setup():
    if config.load_json(config.PAIRING_FILE):
        return
    ident = identity.load_or_create()
    if not config.sdk_token():
        dialog = '''display dialog "Muse Bridge · 输入 Gadget SDK Token（mgst_ 开头）。仅保存在本机。配对后将发一条 A/B 测试题。" default answer "" with hidden answer buttons {"取消", "开始配对"} default button 2 cancel button 1 with title "Muse Bridge" giving up after 600
return text returned of result'''
        result = subprocess.run(['osascript','-e',dialog],capture_output=True,text=True)
        if result.returncode or not result.stdout.strip():
            raise SystemExit("未输入 SDK Token，配对已取消。")
        os.environ[config.SDK_TOKEN_ENV] = result.stdout.strip()
        try:
            token = config.sdk_token()
        except ValueError:
            raise SystemExit('令牌格式无效，请在 gadgets.muse.ai 创建 Gadget SDK Token。')
        finally:
            os.environ.pop(config.SDK_TOKEN_ENV,None)
        (config.state_dir()/config.SDK_TOKEN_FILE).write_text(token)
    # The pinned SDK imports its BlueZ adapter lazily. Replace only the BLE transport on Mac.
    import importlib.util
    source = WORK/'knock/scripts/press_pairing.py'
    import hashlib
    if hashlib.sha256(source.read_bytes()).hexdigest() != '6e20d1310186b6b45cc108dd1c3dcdb4daa05f3c404a4e5908b3e49c1e2d9bcd':
        raise SystemExit('配对组件版本不符。')
    spec=importlib.util.spec_from_file_location("press_pairing",source)
    adapter=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    pair.PairingSession=adapter.PressPairingSession
    pair.SetupController = ConfirmSetup
    ble = types.ModuleType("musegadget.ble_server")
    ble.BleServer = Radio
    sys.modules[ble.__name__] = ble
    def ready(window):
        if not ConfirmSetup.token_only:
            print('网络选择时点列出的现有网络，勿输入密码。',flush=True)
        print('打开 Muse → Settings → Devices → Developer mode，允许社区设备。\n'
              '选择 Add Device → '+window.ble_name+'，仅确认这个名称。请在 10 分钟内完成配对。',flush=True)
    try:
        result = pair.pair(on_open=ready)
    except BluetoothUnavailable as e:
        raise SystemExit(str(e))
    if result.outcome != pair.PairOutcome.PAIRED:
        raise SystemExit('未完成配对，请重新运行。')
    print('配对完成。',flush=True)

if __name__ == '__main__':
    setup()
