"""Compatibility entrypoint for genuine sanitized transcript export."""
from scripts.export_release_logs import export_logs

if __name__ == "__main__":
    export_logs()
