import asyncio, sys

from autogpt_local_executor import macos_grants
from autogpt_local_executor.computer_use import CuaDriverBridge, offered_tools


async def main() -> None:
    print("=====", sys.argv[1])
    bridge = CuaDriverBridge(tools=offered_tools(enable_clipboard=False), binary=None)
    try:
        await bridge.snapshot()
        said = await bridge.call_tool("check_permissions", {"prompt": False}, timeout=20)
        print("allowed:", said.get("structuredContent"))
        listed = await bridge.call_tool("list_windows", {"on_screen_only": True}, timeout=20)
        windows = (listed.get("structuredContent") or {}).get("windows") or []
        print(len(windows), "windows; keys:", sorted(windows[0]) if windows else None)
        for window in windows:
            print("  win", {k: window.get(k) for k in ("app_name", "layer", "z_index", "title", "pid", "window_id", "bounds")})
        for window in macos_grants.windows_to_read(listed)[:12]:
            try:
                read = await bridge.call_tool(
                    "get_window_state",
                    {"pid": window["pid"], "window_id": window["window_id"], "include_screenshot": False, "max_elements": 5},
                    timeout=20,
                )
                text = " ".join(c.get("text", "") for c in read.get("content", []) if c.get("type") == "text")
                print("  read", window.get("app_name"), "layer", window.get("layer"), "isError", read.get("isError"), repr(text[:260]))
            except Exception as exc:  # noqa: BLE001
                print("  read", window.get("app_name"), "raised", type(exc).__name__, str(exc)[:200])
        found = await macos_grants._through_the_driver(None)
        found.pop("picture", None)
        print("the proof:", found)
    finally:
        await bridge.close()


asyncio.run(main())
