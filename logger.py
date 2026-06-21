import sys
from datetime import datetime
from typing import List, Optional, TextIO


class StockyardLogger:
    def __init__(self, log_file: Optional[str] = None, verbose: bool = True):
        self.verbose = verbose
        self.log_file = log_file
        self._log_entries: List[str] = []
        self._file_handle: Optional[TextIO] = None
        if log_file:
            self._file_handle = open(log_file, "w", encoding="utf-8")

    def _format(self, level: str, module: str, message: str) -> str:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return f"[{ts}] [{level:5s}] [{module:10s}] {message}"

    def _write(self, entry: str):
        self._log_entries.append(entry)
        if self.verbose:
            print(entry, file=sys.stdout)
        if self._file_handle:
            self._file_handle.write(entry + "\n")
            self._file_handle.flush()

    def info(self, module: str, message: str):
        self._write(self._format("INFO", module, message))

    def warn(self, module: str, message: str):
        self._write(self._format("WARN", module, message))

    def error(self, module: str, message: str):
        self._write(self._format("ERROR", module, message))

    def debug(self, module: str, message: str):
        self._write(self._format("DEBUG", module, message))

    def section(self, title: str):
        line = "=" * 80
        self._write(line)
        self._write(f"  {title}")
        self._write(line)

    def get_all_logs(self) -> List[str]:
        return list(self._log_entries)

    def close(self):
        if self._file_handle:
            self._file_handle.close()
            self._file_handle = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
