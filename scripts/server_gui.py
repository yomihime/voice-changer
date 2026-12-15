"""Voice Changer Server's PyQt6 / qfluentwidgets entry point."""
from pathlib import Path
import sys
import traceback


if __name__ == "__main__":
    try:
        from server_gui.app import main
        sys.exit(main())
    except Exception:
        report = traceback.format_exc()
        root = Path(__file__).resolve().parents[1]
        try:
            from server_gui.runtime import is_launcher
            if "--launcher" in sys.argv or is_launcher(root):
                from vcctl import data_root
                root = data_root(root)
            log = root / ".runtime/server-gui/gui-error.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(report, encoding="utf-8")
            detail = str(log)
        except Exception:
            detail = report.splitlines()[-1]
        if sys.stderr:
            print(report, file=sys.stderr)
        if sys.platform == "win32" and not any(arg in sys.argv for arg in ("--preview", "--self-test")):
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, f"无法打开服务控制台。详情：\n{detail}",
                                            "Voice Changer Server", 0x10)
        sys.exit(1)
