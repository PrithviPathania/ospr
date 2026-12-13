# OSPR

This document outlines the security considerations and review policies for the OSPR (On Screen Pen Ruler) application.

## Security Constraints

1. **No Network Access**: The OSPR application operates strictly offline. It does not establish network connections, listen on sockets, or transmit telemetry or data over any network interface.
2. **No Dynamic Code Execution**: The application does not use `eval()`, `exec()`, or dynamic code compilation.
3. **No External Subprocesses**: The application does not invoke `subprocess`, `os.system`, or spawn external processes.
4. **File System Boundaries**: The application does not write or persist files outside the designated project boundaries.
5. **Input Safety**: Keyboard and mouse events captured via `pynput` and PySide6 are utilized strictly for canvas drawing and hotkey toggling within the local user session.
