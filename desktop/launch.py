"""Source and PyInstaller entry point; no external Python subprocesses."""
from auction_desktop.__main__ import main

if __name__ == '__main__':
    raise SystemExit(main())
