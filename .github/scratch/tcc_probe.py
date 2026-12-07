#!/usr/bin/env python3
"""Throwaway (never merged): what a Mac says to an app about its permissions.

    python3 tcc_probe.py <out folder> <repo's local_executor folder>

1. System Settings' privacy pages: what each address opens, by its title.
2. An app of its own (Probe.app, ad hoc, opened by macOS): a process of it
   that was started before a permission is given, and a fresh one each
   second. Each is asked whether macOS allows it, before and after the
   permission is given (in the privacy database, as a build machine's
   image does it; nobody is here to flip a switch).
3. macOS's own questions for that app: what each looks like.
4. The driver's calls, through this repo's own look.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

OUT = Path(sys.argv[1]).resolve()
REPO = Path(sys.argv[2]).resolve()
WORK = OUT / "work"
HOME = Path.home()
PROBE = Path("/tmp/Probe.app")
BUNDLE = "co.agpt.scratch.probe"
SYSTEM_DB = "/Library/Application Support/com.apple.TCC/TCC.db"
USER_DB = str(HOME / "Library/Application Support/com.apple.TCC/TCC.db")

WINLIST = r"""
import CoreGraphics
import Foundation
let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as? [[String: Any]] ?? []
for w in list {
    let owner = w[kCGWindowOwnerName as String] as? String ?? ""
    let pid = w[kCGWindowOwnerPID as String] as? Int ?? 0
    let layer = w[kCGWindowLayer as String] as? Int ?? 0
    print("\(owner)\t\(pid)\t\(layer)")
}
"""

TEXTS = """
tell application "System Events"
    set out to ""
    try
        tell (first process whose unix id is {pid})
            repeat with w in windows
                try
                    set out to out & "WINDOW | " & (name of w as string) & linefeed
                end try
                try
                    set els to entire contents of w
                    repeat with e in els
                        try
                            set r to role of e
                            if r is "AXStaticText" or r is "AXButton" then
                                set n to ""
                                set v to ""
                                try
                                    set n to name of e as string
                                end try
                                try
                                    set v to value of e as string
                                end try
                                set out to out & r & " | " & n & " | " & v & linefeed
                            end if
                        end try
                    end repeat
                end try
            end repeat
        end tell
    end try
    return out
end tell
"""

CLICK = """
tell application "System Events"
    try
        tell (first process whose unix id is {pid})
            repeat with w in windows
                try
                    set els to entire contents of w
                    repeat with e in els
                        try
                            if role of e is "AXButton" and (name of e as string) is "{button}" then
                                click e
                                return "clicked"
                            end if
                        end try
                    end repeat
                end try
            end repeat
        end tell
    end try
    return "no"
end tell
"""

CHILD = r'''
import json, os, subprocess, sys, time
log = sys.argv[1]
ASK = """
import json, sys
from ApplicationServices import AXIsProcessTrusted
from Quartz import CGPreflightScreenCaptureAccess
print(json.dumps({"ax": bool(AXIsProcessTrusted()), "sr": bool(CGPreflightScreenCaptureAccess())}))
"""
from ApplicationServices import AXIsProcessTrusted
from Quartz import CGPreflightScreenCaptureAccess
def write(name, said):
    with open(os.path.join(log, name), "a") as f:
        f.write(time.strftime("%H:%M:%S ") + said + "\n")
write("stale.log", "pid %d began" % os.getpid())
while True:
    write("stale.log", json.dumps({"ax": bool(AXIsProcessTrusted()), "sr": bool(CGPreflightScreenCaptureAccess())}))
    fresh = subprocess.run([sys.executable, "-c", ASK], capture_output=True, text=True)
    write("fresh.log", fresh.stdout.strip() or fresh.stderr.strip()[-200:])
    cmd = os.path.join(log, "cmd")
    if os.path.exists(cmd):
        what = open(cmd).read().strip()
        os.remove(cmd)
        code = {
            "ask-ax": "from ApplicationServices import AXIsProcessTrustedWithOptions, kAXTrustedCheckOptionPrompt\nimport time\nprint(AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True}))\ntime.sleep(3)",
            "ask-sr": "from Quartz import CGRequestScreenCaptureAccess\nimport time\nprint(CGRequestScreenCaptureAccess())\ntime.sleep(3)",
            "ls-desktop": "import os\ntry:\n    print('listed', len(os.listdir(os.path.expanduser('~/Desktop'))))\nexcept Exception as e:\n    print('failed', type(e).__name__, e)",
            "ls-documents": "import os\ntry:\n    print('listed', len(os.listdir(os.path.expanduser('~/Documents'))))\nexcept Exception as e:\n    print('failed', type(e).__name__, e)",
            "osa": "import subprocess\nd = subprocess.run(['/usr/bin/osascript', '-e', 'tell application \"System Events\" to count processes'], capture_output=True, text=True)\nprint(d.returncode, d.stdout.strip(), d.stderr.strip())",
        }.get(what)
        if code:
            started = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            write("asks.log", what + " started")
            # Not waited for here: a question of macOS's holds it.
            import threading
            def wait(p=started, w=what):
                out = p.communicate()[0]
                write("asks.log", w + " said: " + out.strip()[-300:])
            threading.Thread(target=wait, daemon=True).start()
    time.sleep(1)
'''


def say(text: str = "") -> None:
    print(text, flush=True)


def run(command: list[str], **how) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True, check=False, **how)


def osa(script: str, seconds: float = 40) -> str:
    try:
        done = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True, timeout=seconds)
    except subprocess.TimeoutExpired:
        return "TIMEOUT"
    return done.stdout if done.returncode == 0 else f"ERROR {done.stderr.strip()[:200]}"


def picture(name: str) -> None:
    run(["/usr/sbin/screencapture", "-x", str(OUT / f"{name}.png")])


def owners() -> set[tuple[str, int]]:
    listed = run([str(WORK / "winlist")])
    found = set()
    for line in listed.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            found.add((parts[0], int(parts[1])))
    return found


def tail(name: str, lines: int = 3) -> str:
    try:
        return " / ".join((OUT / name).read_text().splitlines()[-lines:])
    except OSError:
        return "(nothing)"


def tell(what: str) -> None:
    (OUT / "cmd").write_text(what)


def grant(database: str, service: str, client: str, indirect: str | None = None) -> None:
    """Give `client` (a bundle identifier) `service`, as a build machine's
    image gives its own programs theirs: a row of the privacy database."""
    script = f"""
import sqlite3, sys, time
db = sqlite3.connect({database!r})
db.row_factory = sqlite3.Row
columns = [row[1] for row in db.execute("pragma table_info(access)")]
row = dict.fromkeys(columns)
defaults = {{"service": {service!r}, "client": {client!r}, "client_type": 0, "auth_value": 2, "auth_reason": 4,
            "auth_version": 1, "indirect_object_identifier_type": 0, "indirect_object_identifier": "UNUSED",
            "flags": 0, "last_modified": int(time.time()), "boot_uuid": "UNUSED", "last_reminded": 0, "pid": None, "pid_version": None}}
for name in columns:
    if name in defaults:
        row[name] = defaults[name]
if {indirect!r}:
    row["indirect_object_identifier"] = {indirect!r}
    row["indirect_object_identifier_type"] = 0
db.execute("insert or replace into access (" + ",".join(columns) + ") values (" + ",".join("?" for _ in columns) + ")", [row[c] for c in columns])
db.commit()
print("granted", {service!r}, "to", {client!r}, "columns:", columns)
"""
    done = run(["/usr/bin/sudo", sys.executable, "-c", script])
    say(f"    {done.stdout.strip()[:400]} {done.stderr.strip()[-300:]}")


def new_windows(before: set[tuple[str, int]], seconds: float = 8) -> list[tuple[str, int, str]]:
    """Windows of processes that had none on screen before, with what they say."""
    deadline = time.monotonic() + seconds
    found: list[tuple[str, int, str]] = []
    while time.monotonic() < deadline and not found:
        time.sleep(1)
        for owner, pid in sorted(owners() - before):
            if owner in ("Window Server", "Dock"):
                continue
            words = osa(TEXTS.format(pid=pid), 20)
            if words.strip():
                found.append((owner, pid, words))
    return found


def alert_words() -> str:
    """What the two processes macOS shows its questions in say, read the short way."""
    said = []
    for name in ("UserNotificationCenter", "universalAccessAuthWarn", "CoreServicesUIAgent", "SecurityAgent"):
        got = osa(
            f'tell application "System Events" to if exists process "{name}" then tell process "{name}" '
            "to get {name, (name of every window), (value of every static text of every window), "
            "(name of every button of every window)}",
            15,
        ).strip()
        if got and "ERROR" not in got and got != "TIMEOUT":
            said.append(got)
    return " ## ".join(said)


def show(found: list[tuple[str, int, str]]) -> None:
    say(f"    on the screen: {alert_words()[:700]}")
    for owner, pid, words in found:
        say(f"    a window of {owner} ({pid}):")
        for line in words.splitlines()[:14]:
            say(f"        {line}")


def press(found: list[tuple[str, int, str]], *buttons: str) -> None:
    for name in ("UserNotificationCenter", "universalAccessAuthWarn"):
        for button in buttons:
            got = osa(
                f'tell application "System Events" to tell process "{name}" to click button "{button}" of window 1',
                10,
            )
            if "ERROR" not in got and got != "TIMEOUT":
                say(f"    pressed {button!r} in {name}")
                return
    for owner, pid, _words in found:
        for button in buttons:
            pressed = osa(CLICK.format(pid=pid, button=button), 20).strip()
            if pressed == "clicked":
                say(f"    pressed {button!r} in {owner}")
                return
    say(f"    none of {buttons} could be pressed")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / "winlist.swift").write_text(WINLIST)
    built = run(["/usr/bin/swiftc", "-O", "-o", str(WORK / "winlist"), str(WORK / "winlist.swift")])
    assert built.returncode == 0, built.stderr
    say(run(["/usr/bin/sw_vers"]).stdout)
    say("SIP: " + run(["/usr/bin/csrutil", "status"]).stdout.strip())

    say("\n======== 1. System Settings' pages")
    pages = {
        "Privacy_Accessibility": "control",
        "Privacy_ScreenCapture": "see",
        "Privacy_FilesAndFolders": "folders",
        "Privacy_Automation": "scripts",
    }
    for anchor, name in pages.items():
        run(["/usr/bin/open", f"x-apple.systempreferences:com.apple.preference.security?{anchor}"])
        time.sleep(6)
        title = osa('tell application "System Events" to tell process "System Settings" to get name of window 1').strip()
        words = osa('tell application "System Events" to tell process "System Settings" to get value of every static text of window 1').strip()
        say(f"  {anchor}: window {title!r}; says {words[:300]!r}")
        pid = run(["/usr/bin/pgrep", "-x", "System Settings"]).stdout.split()
        if pid:
            texts = osa(TEXTS.format(pid=pid[0]), 40)
            heads = [line for line in texts.splitlines() if line.startswith("AXStaticText")][:8]
            say("    " + " || ".join(heads)[:700])
        picture(f"settings-{name}")
    run(["/usr/bin/pkill", "-x", "System Settings"])
    time.sleep(2)

    say("\n======== 2. A process of an app, before and after a permission")
    shutil.rmtree(PROBE, ignore_errors=True)
    (PROBE / "Contents" / "MacOS").mkdir(parents=True)
    (PROBE / "Contents" / "Info.plist").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict>'
        "<key>CFBundleExecutable</key><string>Probe</string>"
        f"<key>CFBundleIdentifier</key><string>{BUNDLE}</string>"
        "<key>CFBundleName</key><string>Probe</string>"
        "<key>CFBundlePackageType</key><string>APPL</string>"
        "<key>LSUIElement</key><true/>"
        "<key>NSAppleEventsUsageDescription</key><string>Scratch.</string>"
        "</dict></plist>\n"
    )
    (WORK / "child.py").write_text(CHILD)
    program = PROBE / "Contents" / "MacOS" / "Probe"
    (WORK / "launcher.c").write_text(
        '#include <spawn.h>\n#include <sys/wait.h>\n#include <unistd.h>\nextern char **environ;\n'
        "int main(void) {\n"
        f'    char *argv[] = {{"{sys.executable}", "{WORK / "child.py"}", "{OUT}", NULL}};\n'
        "    pid_t pid;\n"
        f'    if (posix_spawn(&pid, "{sys.executable}", NULL, NULL, argv, environ) != 0) return 1;\n'
        "    int status;\n    waitpid(pid, &status, 0);\n    return 0;\n}\n"
    )
    built = run(["/usr/bin/cc", "-o", str(program), str(WORK / "launcher.c")])
    say(f"  cc: {built.returncode} {built.stderr.strip()[:300]}")
    say("  codesign: " + run(["/usr/bin/codesign", "-s", "-", str(PROBE)]).stderr.strip())
    for name in ("stale.log", "fresh.log", "asks.log", "cmd"):
        (OUT / name).unlink(missing_ok=True)
    run(["/usr/bin/open", str(PROBE)])
    time.sleep(12)
    say(f"  before anything: stale {tail('stale.log')} | fresh {tail('fresh.log')}")
    say("  the app's processes: " + run(["/bin/ps", "-axo", "pid=,ppid=,comm="]).stdout.count("child.py").__str__())

    say("\n  -- macOS's question for controlling the computer")
    before = owners()
    tell("ask-ax")
    found = new_windows(before, 10)
    show(found)
    picture("ask-control")
    press(found, "Deny")
    time.sleep(2)

    say("\n  -- the permission is given (Accessibility)")
    grant(SYSTEM_DB, "kTCCServiceAccessibility", BUNDLE)
    time.sleep(8)
    say(f"  8 s after: stale {tail('stale.log')} | fresh {tail('fresh.log')}")
    if '"ax": true' not in tail("fresh.log", 2):
        say("  (the privacy service is started again, so that it reads its database)")
        run(["/usr/bin/sudo", "/usr/bin/killall", "tccd"])
        time.sleep(8)
        say(f"  8 s after that: stale {tail('stale.log')} | fresh {tail('fresh.log')}")
    time.sleep(20)
    say(f"  28 s after: stale {tail('stale.log')} | fresh {tail('fresh.log')}")

    say("\n  -- macOS's question for recording the screen")
    before = owners()
    tell("ask-sr")
    found = new_windows(before, 10)
    show(found)
    picture("ask-see")
    press(found, "Deny")
    time.sleep(2)
    say("\n  -- the permission is given (Screen Recording)")
    grant(SYSTEM_DB, "kTCCServiceScreenCapture", BUNDLE)
    time.sleep(8)
    say(f"  8 s after: stale {tail('stale.log')} | fresh {tail('fresh.log')}")
    if '"sr": true' not in tail("fresh.log", 2):
        say("  (the privacy service is started again, so that it reads its database)")
        run(["/usr/bin/sudo", "/usr/bin/killall", "tccd"])
        time.sleep(8)
        say(f"  8 s after that: stale {tail('stale.log')} | fresh {tail('fresh.log')}")
    time.sleep(20)
    say(f"  28 s after: stale {tail('stale.log')} | fresh {tail('fresh.log')}")
    say("  -- the permission is taken back (Accessibility)")
    run(["/usr/bin/sudo", "/usr/bin/sqlite3", SYSTEM_DB, f"delete from access where client = '{BUNDLE}' and service = 'kTCCServiceAccessibility'"])
    run(["/usr/bin/sudo", "/usr/bin/killall", "tccd"])
    time.sleep(10)
    say(f"  10 s after: stale {tail('stale.log')} | fresh {tail('fresh.log')}")

    say("\n======== 3. macOS's questions for folders and for scripts")
    before = owners()
    tell("ls-desktop")
    found = new_windows(before, 10)
    show(found)
    picture("ask-folders")
    press(found, "Don\u2019t Allow", "Don't Allow")
    time.sleep(3)
    say(f"  asks: {tail('asks.log', 4)}")
    tell("ls-desktop")
    time.sleep(4)
    say(f"  the same again, after the no: {tail('asks.log', 2)}")
    before = owners()
    tell("ls-documents")
    found = new_windows(before, 10)
    show(found)
    press(found, "Allow", "OK")
    time.sleep(3)
    say(f"  asks: {tail('asks.log', 2)}")

    before = owners()
    tell("osa")
    found = new_windows(before, 12)
    show(found)
    picture("ask-scripts")
    press(found, "Don\u2019t Allow", "Don't Allow")
    time.sleep(4)
    say(f"  asks: {tail('asks.log', 2)}")
    tell("osa")
    time.sleep(5)
    say(f"  the same again, after the no: {tail('asks.log', 2)}")
    for database in (SYSTEM_DB, USER_DB):
        rows = run(["/usr/bin/sudo", "/usr/bin/sqlite3", database, f"select service, client, auth_value, indirect_object_identifier from access where client like '%{BUNDLE}%'"])
        say(f"  {database}: {rows.stdout.strip()} {rows.stderr.strip()[:200]}")
    run(["/usr/bin/pkill", "-f", str(WORK / "child.py")])

    say("\n======== 4. The driver's calls, through this repo's look (as the build machine's own program)")
    env = dict(os.environ, PYTHONPATH=str(REPO))
    for what in ("grants", "prove"):
        code = (
            "from autogpt_local_executor import macos_grants as g\n"
            f"found = g.look({what!r})\n"
            "print(found if found is None or found.picture is None else (found.__class__(**{**found.__dict__, 'picture': b''}), len(found.picture), found.picture[:8]))\n"
        )
        done = run([sys.executable, "-c", code], env=env, timeout=180)
        say(f"  {what}: {done.stdout.strip()[:900]} {done.stderr.strip()[-600:]}")
    raw = (
        "import asyncio, json\n"
        "from autogpt_local_executor.computer_use import CuaDriverBridge, offered_tools\n"
        "from autogpt_local_executor import macos_grants as g\n"
        "async def main():\n"
        "    b = CuaDriverBridge(tools=offered_tools(enable_clipboard=False))\n"
        "    try:\n"
        "        await b.snapshot()\n"
        "        l = await b.call_tool('list_windows', {'on_screen_only': True}, timeout=20)\n"
        "        ws = (l.get('structuredContent') or {}).get('windows') or []\n"
        "        print('windows:', json.dumps(ws[:4])[:1200])\n"
        "        f = g.front_window(l)\n"
        "        print('front:', f)\n"
        "        if f:\n"
        "            s = await b.call_tool('get_window_state', {'pid': f['pid'], 'window_id': f['window_id'], 'include_screenshot': False, 'max_elements': 5}, timeout=20)\n"
        "            print('state isError:', s.get('isError'), 'text:', json.dumps([c.get('text', '')[:500] for c in s.get('content', []) if c.get('type') == 'text']))\n"
        "            print('state structured keys:', sorted((s.get('structuredContent') or {}).keys()))\n"
        "        d = await b.call_tool('get_desktop_state', {'max_image_dimension': 480}, timeout=20)\n"
        "        print('desktop isError:', d.get('isError'), [(c.get('type'), len(c.get('data', '') or c.get('text', ''))) for c in d.get('content', [])], d.get('structuredContent'))\n"
        "    finally:\n"
        "        await b.close()\n"
        "asyncio.run(main())\n"
    )
    done = run([sys.executable, "-c", raw], env=env, timeout=180)
    say(done.stdout.strip()[:5000])
    say(done.stderr.strip()[-1200:])
    shutil.rmtree(PROBE, ignore_errors=True)
    shutil.rmtree(WORK, ignore_errors=True)


if __name__ == "__main__":
    main()
