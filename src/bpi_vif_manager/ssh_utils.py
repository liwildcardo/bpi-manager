"""Shared SSH/SCP helper (device-side command execution and file upload)."""

from __future__ import annotations

import shlex
import subprocess

# Windows: spawn ssh hidden so a windowed GUI build (PyInstaller --windowed)
# never flashes a console window. 0 on other platforms (ignored there).
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def ssh_exec(
    host: str,
    username: str,
    cmd: str,
    timeout: float = 15,
    *,
    script: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Execute a command on the remote host via SSH.

    Args:
        host: Remote host IP or hostname.
        username: SSH username.
        cmd: Shell command to execute remotely.
        timeout: SSH command timeout in seconds.
        script: Script to send on stdin. Use a shell command such as ``sh -s``.

    Returns:
        CompletedProcess result from the SSH subprocess.
    """
    connection = ["ssh", "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=5"]
    destination = f"{username}@{host}"
    if script is not None:
        # Preserve LF when Windows sends a script to a POSIX shell. Alive
        # checks also bound detection of a stalled management connection.
        result = subprocess.run(
            [
                *connection,
                "-T",
                "-o",
                "ServerAliveInterval=2",
                "-o",
                "ServerAliveCountMax=2",
                destination,
                cmd,
            ],
            input=script.encode("utf-8"),
            timeout=timeout,
            capture_output=True,
            creationflags=CREATE_NO_WINDOW,
        )
        return subprocess.CompletedProcess(
            result.args,
            result.returncode,
            result.stdout.decode("utf-8", errors="replace"),
            result.stderr.decode("utf-8", errors="replace"),
        )
    return subprocess.run(
        [*connection, destination, cmd],
        timeout=timeout,
        capture_output=True,
        text=True,
        creationflags=CREATE_NO_WINDOW,
    )


def upload_file(
    host: str,
    username: str,
    local_path: str,
    remote_path: str,
    timeout: int = 60,
) -> subprocess.CompletedProcess:
    """Upload one local file to the remote host over the plain ssh channel.

    Uses `ssh host "cat > remote_path"` with the file piped on stdin: the
    device ships without sftp-server, so scp's SFTP mode cannot work there
    while the shell channel always can.

    Args:
        host: Remote host IP or hostname.
        username: SSH username.
        local_path: Path of the local file to upload.
        remote_path: Destination path on the remote host.
        timeout: Transfer timeout in seconds.

    Returns:
        CompletedProcess result from the ssh subprocess.
    """
    with open(local_path, "rb") as f:
        return subprocess.run(
            [
                "ssh",
                "-o",
                "StrictHostKeyChecking=no",
                "-o",
                "ConnectTimeout=5",
                f"{username}@{host}",
                f"cat > {shlex.quote(remote_path)}",
            ],
            stdin=f,
            timeout=timeout,
            capture_output=True,
            text=True,
            creationflags=CREATE_NO_WINDOW,
        )
