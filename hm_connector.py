"""Compatibility entry point. New client configurations use haisom_connector.py."""
from pathlib import Path
import sys

if __name__ == "__main__":
    if sys.flags.isolated:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
    from haisom_connector import main
    sys.exit(main())
