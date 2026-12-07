import importlib.metadata
import json
import urllib.request
from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Run runtime security posture checks and query OSV.dev for known Python package vulnerabilities."

    CORE_PACKAGES = [
        'Django', 'django-filter', 'pillow', 'psycopg2-binary',
        'dj-database-url', 'whitenoise', 'gunicorn', 'cloudinary',
        'django-cloudinary-storage', 'urllib3', 'requests', 'sqlparse',
        'segno', 'asgiref', 'certifi',
    ]

    def handle(self, *args, **options):
        self.stdout.write("=== PRC SURGICAL Security Posture & Dependency Scan ===")

        checks = [
            ('DEBUG is False', not settings.DEBUG),
            ('SECRET_KEY >= 50 chars & non-default', len(settings.SECRET_KEY) >= 50 and not settings.SECRET_KEY.startswith('django-insecure-')),
            ('ALLOWED_HOSTS excludes wildcard *', '*' not in settings.ALLOWED_HOSTS),
            ('X_FRAME_OPTIONS is DENY', getattr(settings, 'X_FRAME_OPTIONS', '') == 'DENY'),
            ('SESSION_COOKIE_HTTPONLY is True', bool(getattr(settings, 'SESSION_COOKIE_HTTPONLY', False))),
            ('CSRF_COOKIE_HTTPONLY is True', bool(getattr(settings, 'CSRF_COOKIE_HTTPONLY', False))),
            ('SECURE_CONTENT_TYPE_NOSNIFF is True', bool(getattr(settings, 'SECURE_CONTENT_TYPE_NOSNIFF', False))),
        ]
        for label, passed in checks:
            mark = '[PASS]' if passed else '[WARN]'
            self.stdout.write(f" {mark} {label}")

        queries = []
        pkgs = []
        for pkg in self.CORE_PACKAGES:
            try:
                dist = importlib.metadata.distribution(pkg)
                queries.append({'package': {'name': dist.metadata['Name'], 'ecosystem': 'PyPI'}, 'version': dist.version})
                pkgs.append((dist.metadata['Name'], dist.version))
            except importlib.metadata.PackageNotFoundError:
                continue

        try:
            req = urllib.request.Request(
                'https://api.osv.dev/v1/querybatch',
                data=json.dumps({'queries': queries}).encode('utf-8'),
                headers={'Content-Type': 'application/json'},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode('utf-8'))

            total_vulns = 0
            for (name, ver), res in zip(pkgs, data.get('results', [])):
                vulns = res.get('vulns', [])
                total_vulns += len(vulns)
                if vulns:
                    ids = [v.get('id') for v in vulns]
                    self.stdout.write(self.style.WARNING(f" [VULN] {name}=={ver}: {ids}"))
                else:
                    self.stdout.write(f" [OK]   {name}=={ver} (0 known OSV advisories)")

            if total_vulns == 0:
                self.stdout.write(self.style.SUCCESS("Dependency scan passed: 0 known OSV advisories across core packages."))
            else:
                self.stdout.write(self.style.ERROR(f"Dependency scan found {total_vulns} advisory/advisories."))
        except Exception as exc:
            self.stdout.write(self.style.WARNING(f" [WARN] Could not query OSV.dev API: {exc}"))
