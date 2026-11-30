"""Back up the ERP database and data volume to a remote host over SFTP."""

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory

def upload_private_backup(sftp, directory, archive, name):
    mode = sftp.stat(directory).st_mode
    if mode is None or not stat.S_ISDIR(mode) or mode & 0o077:
        raise PermissionError("Backup destination must be a private directory")
    sftp.chdir(directory)
    partial = f".{name}.partial"
    with archive.open("rb") as source:
        # Exclusive creation protects an existing upload from truncation.
        remote = sftp.open(partial, "wx")
        try:
            with remote:
                sftp.chmod(partial, 0o600)
                mode = sftp.lstat(partial).st_mode
                if mode is None or not stat.S_ISREG(mode) or stat.S_IMODE(mode) != 0o600:
                    raise PermissionError("Backup file permissions could not be confirmed")
                shutil.copyfileobj(source, remote)
            sftp.rename(partial, name)
        except Exception:
            try:
                sftp.remove(partial)
            except OSError:
                pass
            raise


def main():
    import paramiko

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", required=True, type=Path)
    parser.add_argument("--ssh-env-file", required=True, type=Path)
    parser.add_argument("--remote-dir", required=True)
    parser.add_argument("--keep", type=int, default=14)
    args = parser.parse_args()
    if not args.remote_dir.startswith("/") or args.keep < 1:
        parser.error("Use an absolute backup directory and keep at least one backup")

    ssh = dict(
        line.strip().split("=", 1)
        for line in args.ssh_env_file.read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#") and "=" in line
    )
    compose = [
        "docker", "compose", "--env-file", str(args.env_file),
        "-f", str(Path(__file__).with_name("compose.yml")),
    ]
    name = datetime.now(timezone.utc).strftime("opencons-%Y%m%dT%H%M%SZ.tar")

    with paramiko.SSHClient() as client, TemporaryDirectory() as workdir:
        client.load_system_host_keys()
        client.connect(
            ssh["N9_247_HOST"], port=int(ssh["N9_247_SSH_PORT"]),
            username=ssh["N9_247_USER"], password=ssh["N9_247_PASSWORD"],
            timeout=10, auth_timeout=10, look_for_keys=False, allow_agent=False,
        )
        _, output, _ = client.exec_command(
            f"umask 077; mkdir -p -- {shlex.quote(args.remote_dir)}"
        )
        if output.channel.recv_exit_status():
            raise RuntimeError("Could not create the remote backup directory")

        root = Path(workdir)
        running = subprocess.check_output(
            [*compose, "ps", "--status", "running", "--quiet", "app"], text=True
        ).strip()
        if running:
            subprocess.run([*compose, "stop", "app"], check=True)
        try:
            with (root / "database.dump").open("wb") as dump:
                subprocess.run(
                    [*compose, "exec", "-T", "postgres", "pg_dump", "-Fc",
                     "-U", "oe", "-d", "openestimate"], stdout=dump, check=True,
                )
            with (root / "data.tar.gz").open("wb") as data:
                subprocess.run(
                    [*compose, "run", "--no-deps", "--rm", "--entrypoint", "tar",
                     "app", "-C", "/data", "-czf", "-", "."], stdout=data, check=True,
                )
        finally:
            if running:
                subprocess.run([*compose, "start", "app"], check=True)

        archive = root / name
        subprocess.run(
            ["tar", "-C", str(root), "-cf", str(archive), "database.dump", "data.tar.gz"],
            check=True,
        )
        with client.open_sftp() as sftp:
            upload_private_backup(sftp, args.remote_dir, archive, name)
            backups = sorted(
                path for path in sftp.listdir()
                if re.fullmatch(r"opencons-\d{8}T\d{6}Z\.tar", path)
            )
            for path in backups[:-args.keep]:
                sftp.remove(path)
        print(f"Uploaded {name} ({os.path.getsize(archive)} bytes)")


if __name__ == "__main__":
    main()
