"""Shared SSH helper for simulation module."""

from __future__ import annotations

import subprocess


def ssh_exec(
    host: str,
    username: str,
    cmd: str,
    timeout: int = 15,
) -> subprocess.CompletedProcess:
    """Execute a command on the remote host via SSH.

    Args:
        host: Remote host IP or hostname.
        username: SSH username.
        cmd: Shell command to execute remotely.
        timeout: SSH command timeout in seconds.

    Returns:
        CompletedProcess result from the SSH subprocess.
    """
    return subprocess.run(
        [
            "ssh",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "ConnectTimeout=5",
            f"{username}@{host}",
            cmd,
        ],
        timeout=timeout,
        capture_output=True,
        text=True,
    )


def scp_upload(
    host: str,
    username: str,
    local_path: str,
    remote_path: str,
    timeout: int = 60,
) -> subprocess.CompletedProcess:
    """Upload one local file to the remote host via scp.

    Args:
        host: Remote host IP or hostname.
        username: SSH username.
        local_path: Path of the local file to upload.
        remote_path: Destination path on the remote host.
        timeout: Transfer timeout in seconds.

    Returns:
        CompletedProcess result from the scp subprocess.
    """
    return subprocess.run(
        [
            "scp",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "ConnectTimeout=5",
            local_path,
            f"{username}@{host}:{remote_path}",
        ],
        timeout=timeout,
        capture_output=True,
        text=True,
    )
