import gzip
import io
import os
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from catalogue.security_utils import decrypt_bytes, encrypt_bytes


class Command(BaseCommand):
    help = "Create or verify a gzip-compressed, Encrypt-then-MAC (HMAC-SHA256 CTR) encrypted catalog database backup."

    def add_arguments(self, parser):
        parser.add_argument('--output-dir', default='backups', help='Destination folder relative to BASE_DIR')
        parser.add_argument('--verify', default=None, help='Path to an encrypted .bak.enc archive to verify integrity')

    def _get_backup_key(self) -> str:
        key = (os.environ.get('BACKUP_ENCRYPTION_KEY') or getattr(settings, 'BACKUP_ENCRYPTION_KEY', '') or '').strip()
        if len(key) < 32:
            raise CommandError(
                'BACKUP_ENCRYPTION_KEY (>= 32 characters) must be set in environment variables to run encrypted backups.'
            )
        return key

    def handle(self, *args, **options):
        key = self._get_backup_key()
        verify_path = options.get('verify')

        if verify_path:
            target = Path(verify_path)
            if not target.exists():
                raise CommandError(f'Backup archive not found: {target}')
            encrypted = target.read_bytes()
            gz_bytes = decrypt_bytes(encrypted, purpose=b'backup-v1', master_secret=key)
            raw_json = gzip.decompress(gz_bytes).decode('utf-8')
            self.stdout.write(self.style.SUCCESS(f"[OK] Backup integrity & MAC verified ({len(raw_json)} JSON bytes decrypted cleanly)."))
            return

        out_dir = Path(settings.BASE_DIR) / options['output_dir']
        out_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%SZ')
        out_file = out_dir / f'prcsurgical_catalog_{timestamp}.json.gz.enc'

        buf = io.StringIO()
        call_command(
            'dumpdata',
            'catalogue',
            exclude=['catalogue.SecurityAuditLog'],
            indent=2,
            stdout=buf,
        )
        compressed = gzip.compress(buf.getvalue().encode('utf-8'), compresslevel=9)
        encrypted = encrypt_bytes(compressed, purpose=b'backup-v1', master_secret=key)

        out_file.write_bytes(encrypted)
        try:
            os.chmod(out_file, 0o600)
        except OSError:
            pass

        self.stdout.write(self.style.SUCCESS(f"[OK] Encrypted backup written: {out_file} ({len(encrypted)} bytes)"))
