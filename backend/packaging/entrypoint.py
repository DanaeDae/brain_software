"""Frozen CLI entry point; launch with `eeg-backend.exe serve --port 8000`."""

from multiprocessing import freeze_support

from eeg_backend.cli import main

if __name__ == "__main__":
    freeze_support()
    main()
