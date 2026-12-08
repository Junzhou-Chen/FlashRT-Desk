import argparse
import os
import signal
import threading
import webbrowser
from pathlib import Path

from .service import Desk
from .server import Server


def instance_lock(path, reopen):
    handle = path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            if not handle.read(1):
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        try:
            port = path.with_suffix(".port").read_text().strip()
        except OSError:
            port = ""
        if reopen and port.isdecimal() and 0 < int(port) <= 65535:
            webbrowser.open(f"http://127.0.0.1:{port}")
            raise SystemExit(0)
        raise SystemExit(
            "此数据目录已有工作台在运行。请打开现有窗口，或使用 --data 指定其他目录。"
        )
    return handle


def main():
    cli = argparse.ArgumentParser(description="FlashRT Desk")
    cli.add_argument("--port", type=int, default=7810)
    cli.add_argument("--data", type=Path, default=Path.home() / ".flashrt-desk")
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--no-browser", action="store_true")
    group.add_argument(
        "--desktop", action="store_true", help="Open a native window (desktop extra)"
    )
    args = cli.parse_args()
    args.data.mkdir(parents=True, exist_ok=True)
    with instance_lock(args.data / "instance.lock", not args.no_browser):
        desk = Desk(args.data)
        try:
            server = Server(args.port, desk)
        except OSError as exc:
            cli.exit(1, f"无法启动本地服务：{exc}\n")
        url = f"http://127.0.0.1:{server.server_port}"
        (args.data / "instance.port").write_text(str(server.server_port))
        print(url, flush=True)

        def shutdown(*_):
            raise KeyboardInterrupt

        signal.signal(signal.SIGTERM, shutdown)
        try:
            if args.desktop:
                try:
                    import webview
                except ImportError:
                    cli.exit(
                        1,
                        '原生窗口需要安装桌面依赖：python -m pip install ".[desktop]"\n',
                    )
                threading.Thread(target=server.serve_forever, daemon=True).start()
                try:
                    webview.create_window(
                        "FlashRT Desk", url, width=1280, height=850, min_size=(760, 560)
                    )
                    webview.start()
                finally:
                    server.shutdown()
            else:
                if not args.no_browser:
                    webbrowser.open(url)
                server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            desk.close()
            server.server_close()


if __name__ == "__main__":
    main()
