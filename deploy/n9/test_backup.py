import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from backup import upload_private_backup


class BackupUploadTests(unittest.TestCase):
    def test_private_file_before_first_byte(self):
        with tempfile.TemporaryDirectory() as temp:
            src = Path(temp) / "backup.tar"
            src.write_bytes(b"backup contents")
            sftp = MagicMock()
            sftp.stat.return_value = SimpleNamespace(st_mode=stat.S_IFDIR | 0o700)
            sftp.lstat.return_value = SimpleNamespace(st_mode=stat.S_IFREG | 0o600)
            events = []
            remote = MagicMock()
            remote.__enter__.return_value = remote
            remote.write.side_effect = lambda data: events.append(("write", data))
            sftp.open.return_value = remote
            sftp.chmod.side_effect = lambda name, mode: events.append(("chmod", mode))
            upload_private_backup(sftp, "/backups", src, "backup.tar")
            self.assertEqual(events, [("chmod", 0o600), ("write", b"backup contents")])
            sftp.open.assert_called_once_with(".backup.tar.partial", "wx")
            sftp.rename.assert_called_once_with(".backup.tar.partial", "backup.tar")

    def test_refuses_shared_directory_before_creating_file(self):
        sftp = MagicMock()
        sftp.stat.return_value = SimpleNamespace(st_mode=stat.S_IFDIR | 0o755)
        with self.assertRaises(PermissionError):
            upload_private_backup(sftp, "/backups", Path("unused"), "backup.tar")
        sftp.open.assert_not_called()

    def test_permission_failure_removes_empty_partial(self):
        sftp = MagicMock()
        sftp.stat.return_value = SimpleNamespace(st_mode=stat.S_IFDIR | 0o700)
        sftp.chmod.side_effect = PermissionError("denied")
        with tempfile.NamedTemporaryFile() as src, self.assertRaises(PermissionError):
            upload_private_backup(sftp, "/backups", Path(src.name), "backup.tar")
        sftp.remove.assert_called_once_with(".backup.tar.partial")
        sftp.rename.assert_not_called()

    def test_existing_partial_is_not_removed_or_overwritten(self):
        sftp = MagicMock()
        sftp.stat.return_value = SimpleNamespace(st_mode=stat.S_IFDIR | 0o700)
        sftp.open.side_effect = FileExistsError("already exists")
        with tempfile.NamedTemporaryFile() as src, self.assertRaises(FileExistsError):
            upload_private_backup(sftp, "/backups", Path(src.name), "backup.tar")
        sftp.remove.assert_not_called()
        sftp.chmod.assert_not_called()

    def test_unconfirmed_mode_prevents_writing(self):
        sftp = MagicMock()
        sftp.stat.return_value = SimpleNamespace(st_mode=stat.S_IFDIR | 0o700)
        sftp.lstat.return_value = SimpleNamespace(st_mode=stat.S_IFREG | 0o644)
        remote = sftp.open.return_value.__enter__.return_value
        with tempfile.NamedTemporaryFile() as src, self.assertRaises(PermissionError):
            upload_private_backup(sftp, "/backups", Path(src.name), "backup.tar")
        remote.write.assert_not_called()
        sftp.remove.assert_called_once_with(".backup.tar.partial")


if __name__ == "__main__":
    unittest.main()
