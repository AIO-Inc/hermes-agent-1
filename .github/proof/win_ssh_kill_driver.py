"""Windows live proof driver: SSH backend into a Windows OpenSSH host whose DefaultShell is MSYS2
bash. A foreground command is cut (timeout / interrupt); count what is left running on the host.

usage: python win_ssh_kill_driver.py <tree> <leg> <user> <keyfile>
Prints one ``RESULT {json}`` line per case.
"""
import json, os, subprocess, sys, tempfile, threading, time

tree, leg, user, key = sys.argv[1:5]
sys.path.insert(0, tree)
os.environ["HERMES_HOME"] = tempfile.mkdtemp(prefix=f"home-{leg}-")


def survivors(tag: str) -> list:
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*" + tag + "*' -and "
          "$_.CommandLine -notlike '*Get-CimInstance*' } | ForEach-Object { \"$($_.ProcessId) $($_.Name)\" }")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                         stdin=subprocess.DEVNULL, timeout=60).stdout
    return [line.strip() for line in out.splitlines() if line.strip()]


def reap(rows: list) -> None:
    for row in rows:
        subprocess.run(["taskkill", "/T", "/F", "/PID", row.split()[0]], capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=30)


from terminal_backends.ssh import SSHEnvironment  # noqa: E402
from tools.context import set_interrupt  # noqa: E402

env = SSHEnvironment(host="127.0.0.1", user=user, port=22, key_path=key, cwd="~", sync_files=False)
hello = env.execute("echo hello-$((40+2)); uname -s; command -v bash taskkill ps", timeout=30)
print("RESULT " + json.dumps({"leg": leg, "case": "normal", "rc": hello["returncode"],
                              "output": hello["output"].strip()}), flush=True)

CASES = [
    ("native-child", "ping -n 311 127.0.0.1 >/dev/null", "-n 311"),
    ("native-grandchild-pipeline", 'cmd //c "ping -n 312 127.0.0.1" | cat', "-n 312"),
    ("msys-child", "sleep 313", "sleep 313"),
    ("silent-native-grandchild", 'cmd //c "ping -n 315 127.0.0.1 >NUL"', "-n 315"),
    ("silent-native-grandchild-bg-pipe", 'cmd //c "ping -n 316 127.0.0.1 >NUL" </dev/null >/dev/null 2>&1', "-n 316"),
]
for name, command, tag in CASES:
    t0 = time.monotonic()
    r = env.execute(command, timeout=6)
    dt = round(time.monotonic() - t0, 2)
    time.sleep(5)
    left = survivors(tag)
    print("RESULT " + json.dumps({"leg": leg, "case": name, "path": "timeout=6", "rc": r["returncode"],
                                  "elapsed_s": dt, "survivors": left}), flush=True)
    reap(left)

res: dict = {}


def _run() -> None:
    res["tid"] = __import__("threading").get_ident()
    t = time.monotonic()
    res["r"] = env.execute('cmd //c "ping -n 314 127.0.0.1"', timeout=120)
    res["dt"] = round(time.monotonic() - t, 2)


th = threading.Thread(target=_run)
th.start()
time.sleep(4)
set_interrupt(True, res["tid"])
th.join(60)
set_interrupt(False, res["tid"])
time.sleep(5)
left = survivors("-n 314")
print("RESULT " + json.dumps({"leg": leg, "case": "native-grandchild", "path": "interrupt",
                              "rc": res.get("r", {}).get("returncode"), "elapsed_s": res.get("dt"),
                              "survivors": left}), flush=True)
reap(left)

proc = env._run_bash('cmd //c "ping -n 317 127.0.0.1 >NUL"')
time.sleep(4)
started = len(survivors("-n 317"))
env._force_kill_process(proc)
time.sleep(5)
left = survivors("-n 317")
print("RESULT " + json.dumps({"leg": leg, "case": "silent-native-grandchild", "path": "hard-exit kill",
                              "started": started, "survivors": left}), flush=True)
reap(left)
env.cleanup()
