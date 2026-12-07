import json
import os
from collections import Counter
from django.conf import settings
from django.core.management.base import BaseCommand
from catalogue.models import HealthCategory, HealthCondition, Medicine


def _static_or_media_exists(url: str) -> bool:
    """Check whether a local `/static/` or `/media/` path resolves cleanly on disk."""
    if not url:
        return False
    if url.startswith('https://'):
        return True
    if url.startswith('/static/'):
        rel = url[len('/static/'):].lstrip('/')
        return os.path.isfile(os.path.join(settings.BASE_DIR, 'static', rel)) or os.path.isfile(
            os.path.join(settings.STATIC_ROOT or '', rel)
        )
    if url.startswith('/media/'):
        rel = url[len('/media/'):].lstrip('/')
        return os.path.isfile(os.path.join(settings.MEDIA_ROOT, rel))
    return False


class Command(BaseCommand):
    help = 'Audit catalogue category/medicine images, thin descriptions, and duplicate copy for SEO quality.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--format',
            choices=['text', 'json'],
            default='text',
            help='Output format (text or json)',
        )

    def handle(self, *args, **options):
        cat_missing_images = []
        cat_unmapped = []
        for cat in HealthCategory.objects.order_by('name'):
            img_url = cat.get_image_url()
            if 'health_categories_hero' in img_url:
                cat_unmapped.append({'slug': cat.slug, 'name': cat.name, 'fallback': img_url})
            if not _static_or_media_exists(img_url):
                cat_missing_images.append({'slug': cat.slug, 'name': cat.name, 'url': img_url})

        active_meds = list(Medicine.objects.filter(is_active=True).order_by('name'))
        med_missing_images = []
        thin_description_slugs = []
        overview_counts = Counter()

        for m in active_meds:
            img_url = m.get_display_image_url
            if not _static_or_media_exists(img_url):
                med_missing_images.append({'slug': m.slug, 'name': m.name, 'url': img_url})

            desc_len = len((m.description or '').strip())
            ov = ' '.join((m.overview or '').split()).strip()
            if ov:
                overview_counts[ov] += 1
            if desc_len < 40:
                thin_description_slugs.append({
                    'slug': m.slug,
                    'name': m.name,
                    'description_len': desc_len,
                    'overview_len': len(ov),
                })

        duplicate_overviews = [
            {'count': cnt, 'sample_overview': txt[:120]}
            for txt, cnt in overview_counts.most_common()
            if cnt > 1
        ]

        report = {
            'total_categories': HealthCategory.objects.count(),
            'total_conditions': HealthCondition.objects.count(),
            'total_active_medicines': len(active_meds),
            'categories_missing_on_disk': cat_missing_images,
            'categories_using_fallback_hero': cat_unmapped,
            'medicines_missing_image_on_disk': med_missing_images,
            'medicines_with_thin_description_count': len(thin_description_slugs),
            'medicines_with_thin_description_sample': thin_description_slugs[:20],
            'duplicate_overview_groups': duplicate_overviews,
            'duplicate_overview_total_rows': sum(d['count'] for d in duplicate_overviews),
        }

        if options['format'] == 'json':
            self.stdout.write(json.dumps(report, indent=2))
            return

        self.stdout.write(self.style.SUCCESS('=== PRC SURGICAL SEO CONTENT & ASSET AUDIT ==='))
        self.stdout.write(
            f"Categories: {report['total_categories']} | Conditions: {report['total_conditions']} | Active Medicines: {report['total_active_medicines']}"
        )
        self.stdout.write(f"Category image 404s on disk: {len(cat_missing_images)}")
        self.stdout.write(f"Categories using fallback image (upload custom .webp in future): {len(cat_unmapped)}")
        for c in cat_unmapped:
            self.stdout.write(f"  - {c['slug']} ({c['name']}) -> {c['fallback']}")
        self.stdout.write(f"Medicine image 404s on disk: {len(med_missing_images)}")
        self.stdout.write(f"Active medicines with thin/empty description (<40 chars): {len(thin_description_slugs)}")
        self.stdout.write(
            f"Duplicate overview template clusters: {len(duplicate_overviews)} groups covering {report['duplicate_overview_total_rows']} medicines"
        )
        for g in duplicate_overviews[:5]:
            self.stdout.write(f"  - [{g['count']}x] {g['sample_overview']}...")
