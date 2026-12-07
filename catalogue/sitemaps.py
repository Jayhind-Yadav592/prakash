"""
Django Sitemap definitions for PRC SURGICAL.
- Uses SITE_BASE_URL cleanly without requiring django.contrib.sites database rows.
- Includes `lastmod` strictly on models that have a real `updated_at` timestamp (Medicine, HealthCategory).
- Excludes /search/, /admin/, /dashboard/, /api/, and inactive products.
"""

from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from .models import HealthCategory, HealthCondition, Medicine, RegionLandingPage
from .seo_utils import get_site_object


class BaseSEOSitemap(Sitemap):
    """Anchors sitemap absolute `<loc>` URLs directly to settings.SITE_BASE_URL."""

    def get_urls(self, page=1, site=None, protocol=None):
        site_obj, proto = get_site_object()
        return super().get_urls(page=page, site=site_obj, protocol=proto)


class StaticViewSitemap(BaseSEOSitemap):
    def items(self):
        return [
            ('catalogue:home', 1.0, 'daily'),
            ('catalogue:medicine_list', 0.9, 'daily'),
            ('catalogue:category_list', 0.9, 'weekly'),
            ('catalogue:quality_standards', 0.8, 'monthly'),
            ('catalogue:about', 0.7, 'monthly'),
            ('catalogue:contact', 0.7, 'monthly'),
            ('catalogue:faq', 0.7, 'monthly'),
            ('catalogue:privacy_policy', 0.3, 'yearly'),
            ('catalogue:terms_conditions', 0.3, 'yearly'),
            ('catalogue:disclaimer', 0.3, 'yearly'),
        ]

    def location(self, item):
        return reverse(item[0])

    def priority(self, item):
        return item[1]

    def changefreq(self, item):
        return item[2]


class HealthCategorySitemap(BaseSEOSitemap):
    changefreq = 'weekly'
    priority = 0.8

    def items(self):
        return HealthCategory.objects.order_by('id')

    def location(self, obj):
        return reverse('catalogue:category_detail', kwargs={'slug': obj.slug})

    def lastmod(self, obj):
        return obj.updated_at


class HealthConditionSitemap(BaseSEOSitemap):
    """HealthCondition does NOT have an `updated_at` field, so `lastmod` is omitted intentionally."""

    changefreq = 'weekly'
    priority = 0.7

    def items(self):
        return HealthCondition.objects.select_related('category').order_by('id')

    def location(self, obj):
        return reverse(
            'catalogue:condition_detail',
            kwargs={'category_slug': obj.category.slug, 'condition_slug': obj.slug},
        )


class MedicineSitemap(BaseSEOSitemap):
    changefreq = 'weekly'
    priority = 0.8

    def items(self):
        return Medicine.objects.filter(is_active=True, is_indexable=True).order_by('id')

    def location(self, obj):
        return reverse('catalogue:medicine_detail', kwargs={'slug': obj.slug})

    def lastmod(self, obj):
        return obj.updated_at


class RegionSitemap(BaseSEOSitemap):
    changefreq = 'monthly'
    priority = 0.8

    def items(self):
        return RegionLandingPage.objects.filter(is_published=True).order_by('display_order', 'slug')

    def location(self, obj):
        return reverse('catalogue:region_detail', kwargs={'slug': obj.slug})

    def lastmod(self, obj):
        return obj.updated_at
        return reverse('catalogue:medicine_detail', kwargs={'slug': obj.slug})

    def lastmod(self, obj):
        return obj.updated_at
