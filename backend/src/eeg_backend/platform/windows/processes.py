"""Launch a multiprocessing worker from the Windows desktop without a console."""

import subprocess
import sys
from threading import Lock, get_ident

_spawn_lock = Lock()


def start_without_console(process) -> None:
    if sys.platform != "win32":
        process.start()
        return

    from multiprocessing import popen_spawn_win32

    # multiprocessing has no creationflags option. Keep its pipe and handle handoff,
    # including frozen builds, and change only the Win32 call on this launch thread.
    with _spawn_lock:
        winapi = popen_spawn_win32._winapi
        owner = get_ident()

        class ConsolelessWinAPI:
            def __getattr__(self, name):
                return getattr(winapi, name)

            def CreateProcess(self, application, command, process_attrs, thread_attrs,
                              inherit, flags, environment, cwd, startup_info):
                if get_ident() == owner:
                    flags |= subprocess.CREATE_NO_WINDOW
                return winapi.CreateProcess(
                    application, command, process_attrs, thread_attrs, inherit, flags,
                    environment, cwd, startup_info,
                )

        popen_spawn_win32._winapi = ConsolelessWinAPI()
        try:
            process.start()
        finally:
            popen_spawn_win32._winapi = winapi
