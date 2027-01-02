import glob
import json
import os
import re
from html import unescape
from xml.etree import ElementTree as ET

from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from catalogue.models import (
    HealthCategory,
    HealthCondition,
    Manufacturer,
    Medicine,
    RegionLandingPage,
)
from catalogue.seo_utils import safe_json_ld


TEST_SETTINGS = {
    'ALLOWED_HOSTS': ['*'],
    'SITE_BASE_URL': 'https://prakash-murex.vercel.app',
    'VERCEL_ENV': 'production',
    'CANONICAL_REDIRECT_ENABLED': False,
    'SECURE_SSL_REDIRECT': False,
}


@override_settings(**TEST_SETTINGS)
class ComprehensiveSEOTestSuite(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client(HTTP_HOST='prakash-murex.vercel.app', HTTP_X_FORWARDED_PROTO='https')
        self.cat = HealthCategory.objects.create(name='Antibiotics', slug='antibiotics')
        self.missing_asset_cat = HealthCategory.objects.create(name='Sexual Health', slug='sexual-health')
        self.cond = HealthCondition.objects.create(
            name='Respiratory Infections',
            slug='respiratory-infections',
            category=self.cat,
        )
        self.mfg = Manufacturer.objects.create(name='Cipla Ltd', slug='cipla-ltd')

        self.med_with_faqs = Medicine.objects.create(
            name='Amoxicillin 500mg Capsule',
            slug='amoxicillin-500mg-capsule',
            generic_name='Amoxicillin Trihydrate',
            form='Capsule',
            strength='500mg',
            manufacturer=self.mfg,
            category=self.cat,
            subcategory=self.cond,
            overview='Broad-spectrum penicillin antibiotic capsule for international wholesale export.',
            is_active=True,
            is_indexable=True,
            faqs=[
                {
                    'question': 'What documentation accompanies Amoxicillin 500mg exports?',
                    'answer': 'Commercial invoice, packing list, certificate of origin, and batch COA where available.',
                }
            ],
        )
        self.med_no_faqs = Medicine.objects.create(
            name='Azithromycin 250mg Tablet',
            slug='azithromycin-250mg-tablet',
            generic_name='Azithromycin',
            form='Tablet',
            strength='250mg',
            manufacturer=self.mfg,
            category=self.cat,
            subcategory=self.cond,
            overview='Macrolide antibiotic tablet supplied for licensed hospital procurement.',
            is_active=True,
            is_indexable=True,
            faqs=[],
        )
        # Create additional medicines so /medicines/ has page=2 (Paginator size = 12)
        for i in range(1, 13):
            Medicine.objects.create(
                name=f'Cefixime {200 + i}mg Tablet',
                slug=f'cefixime-{200 + i}mg-tablet',
                generic_name='Cefixime',
                form='Tablet',
                strength=f'{200 + i}mg',
                manufacturer=self.mfg,
                category=self.cat,
                is_active=True,
                is_indexable=True,
            )

        self.med_inactive = Medicine.objects.create(
            name='Inactive Drug 10mg',
            slug='inactive-drug-10mg',
            manufacturer=self.mfg,
            category=self.cat,
            is_active=False,
            is_indexable=True,
        )
        self.med_noindex = Medicine.objects.create(
            name='Non Indexable Drug 50mg',
            slug='non-indexable-drug-50mg',
            manufacturer=self.mfg,
            category=self.cat,
            is_active=True,
            is_indexable=False,
        )

    def test_robots_txt_format_headers_and_domain(self):
        resp = self.client.get('/robots.txt')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('text/plain', resp['Content-Type'])
        self.assertEqual(resp['Cache-Control'], 'public, s-maxage=3600, stale-while-revalidate=86400')
        body = resp.content.decode('utf-8')
        for expected in (
            'User-agent: *',
            'Allow: /',
            'Disallow: /admin/',
            'Disallow: /dashboard/',
            'Disallow: /search/',
            'Disallow: /api/',
            'Sitemap: https://prakash-murex.vercel.app/sitemap.xml',
            'Sitemap: https://prakash-murex.vercel.app/herbal/sitemap.xml',
        ):
            self.assertIn(expected, body)

    def test_sitemap_xml_contents_exclusions_and_domain_override(self):
        resp = self.client.get('/sitemap.xml')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('application/xml', resp['Content-Type'])
        self.assertEqual(resp['Cache-Control'], 'public, s-maxage=3600, stale-while-revalidate=86400')
        root = ET.fromstring(resp.content)
        ns = {'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
        locs = [el.text for el in root.findall('sm:url/sm:loc', ns)]

        self.assertIn('https://prakash-murex.vercel.app/', locs)
        self.assertIn('https://prakash-murex.vercel.app/health-categories/antibiotics/', locs)
        self.assertIn('https://prakash-murex.vercel.app/health-categories/antibiotics/respiratory-infections/', locs)
        self.assertIn('https://prakash-murex.vercel.app/medicines/amoxicillin-500mg-capsule/', locs)

        joined = '\n'.join(locs)
        self.assertNotIn('/inactive-drug-10mg/', joined)
        self.assertNotIn('/non-indexable-drug-50mg/', joined)
        self.assertNotIn('/search/', joined)
        self.assertNotIn('/dashboard/', joined)
        self.assertNotIn('/admin/', joined)
        self.assertNotIn('/api/', joined)
        # Draft region landing pages must be excluded while is_published=False
        self.assertNotIn('/export/', joined)

        with override_settings(SITE_BASE_URL='https://custom.pharma.com'):
            r2 = self.client.get('/sitemap.xml')
            self.assertIn('https://custom.pharma.com/medicines/amoxicillin-500mg-capsule/', r2.content.decode('utf-8'))

    def test_meta_tags_titles_h1_og_and_canonicals_across_public_routes(self):
        routes = [
            '/',
            '/medicines/',
            '/health-categories/',
            '/health-categories/antibiotics/',
            '/health-categories/antibiotics/respiratory-infections/',
            '/medicines/amoxicillin-500mg-capsule/',
            '/about/',
            '/quality-standards/',
            '/contact/',
            '/faq/',
            '/privacy-policy/',
            '/terms-and-conditions/',
            '/disclaimer/',
        ]
        seen_titles = set()
        for url in routes:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f'{url} failed with {resp.status_code}')
            html = resp.content.decode('utf-8')
            self.assertIn('<html lang="en">', html)
            self.assertEqual(len(re.findall(r'<h1\b', html, re.I)), 1, f'Expected single H1 on {url}')

            t_match = re.search(r'<title>(.*?)</title>', html, re.S)
            self.assertIsNotNone(t_match, f'Missing title on {url}')
            title = unescape(t_match.group(1)).strip()
            self.assertLessEqual(len(title), 60, f'Title too long on {url}: {title}')
            self.assertNotIn(title, seen_titles, f'Duplicate title on {url}: {title}')
            seen_titles.add(title)

            d_match = re.search(r'<meta\s+name="description"\s+content="(.*?)"', html, re.S)
            self.assertIsNotNone(d_match, f'Missing meta description on {url}')
            desc = unescape(d_match.group(1)).strip()
            self.assertTrue(120 <= len(desc) <= 160, f'Desc len {len(desc)} invalid on {url}: {desc}')

            c_match = re.search(r'<link\s+rel="canonical"\s+href="(.*?)"', html, re.S)
            self.assertIsNotNone(c_match, f'Missing canonical on {url}')
            self.assertEqual(c_match.group(1).strip(), f'https://prakash-murex.vercel.app{url}')

            for tag in ('og:site_name', 'og:type', 'og:title', 'og:description', 'og:url', 'og:image', 'twitter:card'):
                self.assertIn(tag, html, f'Missing {tag} on {url}')
            self.assertNotIn('<meta name="keywords"', html)

    def test_pagination_filter_canonical_and_disallowed_routes(self):
        # Pagination page=2 must self-canonicalize and omit rel=prev/next
        p2 = self.client.get('/medicines/?page=2').content.decode('utf-8')
        self.assertIn('<link rel="canonical" href="https://prakash-murex.vercel.app/medicines/?page=2">', p2)
        self.assertNotIn('rel="prev"', p2)
        self.assertNotIn('rel="next"', p2)

        # Filtered URLs must canonicalize to clean path without query params
        filt = self.client.get('/medicines/?form=Tablet&manufacturer=Cipla&view=list').content.decode('utf-8')
        self.assertIn('<link rel="canonical" href="https://prakash-murex.vercel.app/medicines/">', filt)

        # Robots-disallowed routes must NOT emit noindex meta or canonical
        for blocked in ('/search/?q=amoxicillin', '/dashboard/login/'):
            b_html = self.client.get(blocked).content.decode('utf-8')
            self.assertNotIn('name="robots"', b_html)
            self.assertNotIn('rel="canonical"', b_html)

        # Non-indexable medicine gets meta robots noindex
        ni_html = self.client.get('/medicines/non-indexable-drug-50mg/').content.decode('utf-8')
        self.assertIn('<meta name="robots" content="noindex, follow">', ni_html)

    def test_json_ld_schemas_validity_and_constraints(self):
        med_html = self.client.get('/medicines/amoxicillin-500mg-capsule/').content.decode('utf-8')
        med_blocks = [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', med_html, re.S)]
        med_types = [b['@type'] for b in med_blocks]
        self.assertEqual(med_types, ['Organization', 'BreadcrumbList', 'Product', 'FAQPage'])
        prod = [b for b in med_blocks if b['@type'] == 'Product'][0]
        self.assertNotIn('offers', prod)
        self.assertNotIn('price', prod)
        self.assertNotIn('aggregateRating', prod)

        # Phase 7: semantic heading order (no H3 before H2), descriptive alt, and condition cross-link
        first_h2 = med_html.find('<h2')
        first_h3 = med_html.find('<h3')
        self.assertNotEqual(first_h2, -1)
        self.assertTrue(first_h3 == -1 or first_h2 < first_h3, 'Found <h3> before <h2> on medicine detail page')
        self.assertIn('Amoxicillin 500mg Capsule (Capsule) - Wholesale Supply by PRC SURGICAL', med_html)
        self.assertIn('href="/health-categories/antibiotics/respiratory-infections/"', med_html)

        cond_html = self.client.get('/health-categories/antibiotics/respiratory-infections/').content.decode('utf-8')
        self.assertRegex(cond_html, r'<h1[^>]*>Respiratory Infections — Antibiotics</h1>')

        med_no_faq_html = self.client.get('/medicines/azithromycin-250mg-tablet/').content.decode('utf-8')
        no_faq_blocks = [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', med_no_faq_html, re.S)]
        self.assertNotIn('FAQPage', [b['@type'] for b in no_faq_blocks])

        cat_html = self.client.get('/health-categories/antibiotics/').content.decode('utf-8')
        cat_blocks = [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', cat_html, re.S)]
        self.assertIn('BreadcrumbList', [b['@type'] for b in cat_blocks])
        self.assertIn('CollectionPage', [b['@type'] for b in cat_blocks])

        home_html = self.client.get('/').content.decode('utf-8')
        home_blocks = [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', home_html, re.S)]
        home_types = [b['@type'] for b in home_blocks]
        self.assertEqual(home_types, ['Organization', 'WebSite', 'WholesaleStore'])
        website_schema = [b for b in home_blocks if b['@type'] == 'WebSite'][0]
        self.assertEqual(website_schema['name'], 'PRC SURGICAL')
        self.assertIn('PRC Surgical', website_schema['alternateName'])
        self.assertIn('/medicines/?q={search_term_string}', website_schema['potentialAction']['target']['urlTemplate'])
        local_schema = [b for b in home_blocks if b['@type'] == 'WholesaleStore'][0]
        self.assertEqual(local_schema['address']['postalCode'], '421308')
        self.assertEqual(local_schema['address']['streetAddress'], 'Ambika Nagar, Wani Ali')
        self.assertEqual(local_schema['telephone'], '+91-95293-97379')
        self.assertEqual(local_schema['email'], 'info@prcsurgical.com')
        self.assertIn('<title>PRC SURGICAL | Medical &amp; Surgical Supplies Wholesaler India</title>', home_html)
        self.assertIn('+91 95293 97379', home_html)
        self.assertIn('<span>India</span>', home_html)
        self.assertLessEqual(len(re.findall(r'<link[^>]+rel="preconnect"', home_html)), 4)
        self.assertIn('prc_logo', home_html)
        self.assertIn('wide_product_range', home_html)
        self.assertIn('.webp', home_html)
        self.assertIn('https://www.googletagmanager.com/gtag/js?id=G-EBGLCKNY2B', home_html)
        self.assertIn("gtag('config', 'G-EBGLCKNY2B')", home_html)

        with override_settings(GA4_MEASUREMENT_ID="G-BAD';alert(1);//"):
            bad_ga_html = self.client.get('/').content.decode('utf-8')
            self.assertNotIn('googletagmanager.com/gtag/js', bad_ga_html)
            self.assertNotIn('alert(1)', bad_ga_html)

        for disallowed in ('/search/?q=test', '/dashboard/login/'):
            dis_html = self.client.get(disallowed).content.decode('utf-8')
            self.assertNotIn('googletagmanager.com/gtag/js', dis_html)

        for info_url in ('/about/', '/contact/'):
            info_html = self.client.get(info_url).content.decode('utf-8')
            info_blocks = [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', info_html, re.S)]
            info_types = [b['@type'] for b in info_blocks]
            self.assertIn('BreadcrumbList', info_types)
            self.assertIn('WholesaleStore', info_types)
            self.assertNotIn('WebSite', info_types)

        faq_html = self.client.get('/faq/').content.decode('utf-8')
        self.assertNotIn('SearchAction', faq_html)
        self.assertNotIn('"WebSite"', faq_html)

        escaped = safe_json_ld({'x': '</script><script>alert(1)</script>'})
        self.assertNotIn('</script>', escaped)

    def test_preview_x_robots_tag_and_proxy_ssl_redirect_no_loop(self):
        # Preview deployment header gets X-Robots-Tag: noindex, nofollow (Vercel & Render)
        with override_settings(VERCEL_ENV='preview'):
            prev_resp = self.client.get('/', HTTP_HOST='prakash-git-feature.vercel.app')
            self.assertEqual(prev_resp.get('X-Robots-Tag'), 'noindex, nofollow')

        with override_settings(RENDER_PREVIEW=True, SITE_BASE_URL='https://prc-surgical.onrender.com'):
            render_pr_resp = self.client.get('/', HTTP_HOST='prc-surgical.onrender.com')
            self.assertEqual(render_pr_resp.get('X-Robots-Tag'), 'noindex, nofollow')

        with override_settings(RENDER_PREVIEW=False, SITE_BASE_URL='https://prc-surgical.onrender.com'):
            alt_render_resp = self.client.get('/', HTTP_HOST='prc-pr-12.onrender.com')
            self.assertEqual(alt_render_resp.get('X-Robots-Tag'), 'noindex, nofollow')

            primary_render_resp = self.client.get('/', HTTP_HOST='prc-surgical.onrender.com')
            self.assertEqual(primary_render_resp.status_code, 200)
            self.assertIsNone(primary_render_resp.get('X-Robots-Tag'))
            self.assertIn(
                'Sitemap: https://prc-surgical.onrender.com/sitemap.xml',
                self.client.get('/robots.txt', HTTP_HOST='prc-surgical.onrender.com').content.decode('utf-8'),
            )

        # Production primary host must not emit X-Robots-Tag
        prod_resp = self.client.get('/')
        self.assertIsNone(prod_resp.get('X-Robots-Tag'))

        # Reverse proxy HTTPS header must not cause redirect loops when SECURE_SSL_REDIRECT=True
        with override_settings(SECURE_SSL_REDIRECT=True, SITE_BASE_URL='https://prc-surgical.onrender.com'):
            https_client = Client(HTTP_HOST='prc-surgical.onrender.com')
            r_https = https_client.get('/', HTTP_X_FORWARDED_PROTO='https')
            self.assertEqual(r_https.status_code, 200)
            r_http = https_client.get('/', HTTP_X_FORWARDED_PROTO='http')
            self.assertEqual(r_http.status_code, 301)

    def test_region_draft_gate_missing_asset_fix_and_template_claim_hygiene(self):
        # Seeded drafts remain 404 until published
        self.assertEqual(self.client.get('/export/africa/').status_code, 404)

        reg = RegionLandingPage.objects.filter(slug='africa').first() or RegionLandingPage.objects.create(
            slug='africa',
            region_name='Africa',
            title='Bulk Medicine Exporter to Africa | PRC SURGICAL',
            meta_description='PRC SURGICAL supplies bulk medicines, surgical instruments, and orthopedic products from India to licensed importers and hospitals across Africa.',
            hero_heading='Bulk Pharmaceutical Export Supply to Africa',
            intro_copy='PRC SURGICAL supplies to licensed importers, distributors and hospitals across Africa.',
            catalog_focus='Finished tablets, capsules, injectables, surgical supplies.',
            export_process='B2B proforma inquiry with batch documentation.',
            compliance_notes='Batch COA supplied; buyer holds destination import license.',
        )
        reg.is_published = True
        reg.save()
        try:
            r_pub = self.client.get('/export/africa/')
            self.assertEqual(r_pub.status_code, 200)
            self.assertIn('Export Regions', r_pub.content.decode('utf-8'))
            self.assertIn('/export/africa/', self.client.get('/sitemap.xml').content.decode('utf-8'))
        finally:
            reg.is_published = False
            reg.save()

        # Previously 404 category assets now resolve cleanly to existing static file
        self.assertNotIn('sexual-health.webp', self.missing_asset_cat.get_image_url())

        # Unverified claims and outdated PIN 421302 must never appear in templates
        from django.conf import settings
        tpl_files = glob.glob(os.path.join(settings.BASE_DIR, 'templates', '**', '*.html'), recursive=True)
        for fp in tpl_files:
            txt = open(fp, encoding='utf-8').read()
            m = re.search(r'\b(ISO[\s\-]*13485|ISO[\s\-]*9001|best|guaranteed)\b', txt, re.I)
            self.assertIsNone(m, f'Banned/unverified term {m.group(0) if m else ""} found in {fp}')
            self.assertNotIn('421302', txt, f'Outdated PIN 421302 found in {fp}')


@override_settings(**TEST_SETTINGS)
class Phase4BSeoHubsTestSuite(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client(HTTP_HOST='prakash-murex.vercel.app', HTTP_X_FORWARDED_PROTO='https')
        self.mfg = Manufacturer.objects.create(name='PRC Surgical Devices', slug='prc-surgical-devices')
        self.cat_ortho, _ = HealthCategory.objects.get_or_create(
            slug='orthopedic-products',
            defaults={'name': 'Orthopedic Products'},
        )
        self.cat_surg, _ = HealthCategory.objects.get_or_create(
            slug='surgical-products',
            defaults={'name': 'Surgical Products'},
        )
        self.cat_heart, _ = HealthCategory.objects.get_or_create(
            slug='heart-health',
            defaults={'name': 'Heart Health'},
        )

        from importlib import import_module
        mig = import_module('catalogue.migrations.0010_add_equipment_consumables_hubs')
        self.he_slugs = mig.HOSPITAL_EQUIPMENT_SLUGS
        self.mc_slugs = mig.MEDICAL_CONSUMABLES_SLUGS

        for idx, s in enumerate(self.he_slugs, 1):
            primary_cat = self.cat_surg if s == 'suction-machines' else self.cat_ortho
            Medicine.objects.create(
                name=f'HE Device {idx} ({s})',
                slug=s,
                form='Medical Equipment',
                manufacturer=self.mfg,
                category=primary_cat,
                is_active=True,
                is_indexable=True,
            )

        for idx, s in enumerate(self.mc_slugs, 1):
            primary_cat = self.cat_ortho if s in ('pop-bandage', 'fiberglass-casting-material') else self.cat_surg
            Medicine.objects.create(
                name=f'MC Supply {idx} ({s})',
                slug=s,
                form='Medical Supply',
                manufacturer=self.mfg,
                category=primary_cat,
                is_active=True,
                is_indexable=True,
            )

        # Re-run forward migration callable on populated test catalog and ensure caches refresh
        from django.apps import apps as django_apps
        mig.add_equipment_consumables_hubs(django_apps, None)

        # Inactive SKU assigned to Hospital Equipment must not increment active count
        inactive_med = Medicine.objects.create(
            name='Inactive Walker Unit',
            slug='inactive-walker-unit',
            manufacturer=self.mfg,
            category=self.cat_ortho,
            is_active=False,
        )
        cat_he = HealthCategory.objects.get(slug='hospital-equipment')
        inactive_med.categories.add(cat_he)

        # Dual-linked product (both primary FK and M2M to Orthopedic Products) must count once
        dual_med = Medicine.objects.get(slug='hospital-beds')
        dual_med.categories.add(self.cat_ortho)

        # M2M-only category (Heart Health: 0 primary FK, 2 M2M SKUs) must NOT fall back to 5
        for i in range(1, 3):
            hm = Medicine.objects.create(
                name=f'Cardiac Medicine {i}',
                slug=f'cardiac-medicine-{i}',
                manufacturer=self.mfg,
                category=self.cat_surg,
                is_active=True,
            )
            hm.categories.add(self.cat_heart)

        cache.clear()

    def test_hubs_http_200_exact_counts_and_no_double_counting(self):
        from catalogue.search_engine import _build_catalog_search_index
        from catalogue.views import get_categories_with_counts

        cat_he = HealthCategory.objects.get(slug='hospital-equipment')
        cat_mc = HealthCategory.objects.get(slug='medical-consumables')
        self.assertEqual(cat_he.item_count, 13)
        self.assertEqual(cat_mc.item_count, 18)
        self.assertEqual(self.cat_heart.item_count, 2)
        self.assertEqual(self.cat_ortho.item_count, 14)

        counted = {c.slug: c.item_count for c in get_categories_with_counts()}
        self.assertEqual(counted['hospital-equipment'], 13)
        self.assertEqual(counted['medical-consumables'], 18)
        self.assertEqual(counted['heart-health'], 2)
        self.assertEqual(counted['orthopedic-products'], 14)
        self.assertEqual(counted['surgical-products'], 19)

        search_idx = {c.slug: c.item_count for c in _build_catalog_search_index()['categories']}
        self.assertEqual(search_idx['hospital-equipment'], 13)
        self.assertEqual(search_idx['medical-consumables'], 18)
        self.assertEqual(search_idx['heart-health'], 2)

        for slug, expected in (('hospital-equipment', '13+ Products'), ('medical-consumables', '18+ Products')):
            resp = self.client.get(f'/health-categories/{slug}/')
            self.assertEqual(resp.status_code, 200)
            self.assertIn(expected, resp.content.decode('utf-8'))

    def test_migration_is_reversible_and_preserves_primary_fk(self):
        from importlib import import_module
        from django.apps import apps as django_apps

        mig = import_module('catalogue.migrations.0010_add_equipment_consumables_hubs')
        # Clear extra test-only non-migration M2M link before testing full clean rollback
        Medicine.objects.get(slug='inactive-walker-unit').categories.clear()
        mig.remove_equipment_consumables_hubs(django_apps, None)
        self.assertFalse(HealthCategory.objects.filter(slug='hospital-equipment').exists())
        self.assertFalse(HealthCategory.objects.filter(slug='medical-consumables').exists())
        self.assertEqual(Medicine.objects.get(slug='hospital-beds').category, self.cat_ortho)
        self.assertEqual(Medicine.objects.get(slug='surgical-mesh-hernia-mesh').category, self.cat_surg)

        mig.add_equipment_consumables_hubs(django_apps, None)
        self.assertEqual(HealthCategory.objects.get(slug='hospital-equipment').item_count, 13)
        self.assertEqual(HealthCategory.objects.get(slug='medical-consumables').item_count, 18)

    def test_seo_metadata_schema_assets_canonicals_and_internal_links(self):
        hub_slugs = (
            'hospital-equipment',
            'medical-consumables',
            'surgical-products',
            'orthopedic-products',
        )
        seen_titles = set()
        for slug in hub_slugs:
            cat = HealthCategory.objects.get(slug=slug)
            self.assertRegex(
                cat.get_image_url(),
                rf'/images/health-categories/{re.escape(slug)}(\.[0-9a-f]+)?\.webp$',
                f'Expected hashed or unhashed {slug}.webp for {slug}, got {cat.get_image_url()}',
            )
            url = f'/health-categories/{slug}/'
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            html = resp.content.decode('utf-8')
            self.assertEqual(len(re.findall(r'<h1\b', html, re.I)), 1)

            title = unescape(re.search(r'<title>(.*?)</title>', html, re.S).group(1)).strip()
            self.assertLessEqual(len(title), 60, f'Title exceeds 60 chars: {title}')
            self.assertNotIn(title, seen_titles)
            seen_titles.add(title)

            desc = unescape(re.search(r'<meta\s+name="description"\s+content="(.*?)"', html, re.S).group(1)).strip()
            self.assertTrue(120 <= len(desc) <= 160, f'Bad desc len {len(desc)} on {url}')

            blocks = [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)]
            types = [b['@type'] for b in blocks]
            self.assertIn('CollectionPage', types)
            self.assertIn('BreadcrumbList', types)
            coll = [b for b in blocks if b['@type'] == 'CollectionPage'][0]
            self.assertEqual(coll['mainEntity']['@type'], 'ItemList')
            self.assertNotIn('offers', json.dumps(blocks))
            self.assertNotIn('aggregateRating', json.dumps(blocks))

        # Cross-hub reciprocal links & footer links
        self.assertIn('/health-categories/medical-consumables/', self.client.get('/health-categories/surgical-products/').content.decode('utf-8'))
        self.assertIn('/health-categories/surgical-products/', self.client.get('/health-categories/medical-consumables/').content.decode('utf-8'))
        self.assertIn('/health-categories/hospital-equipment/', self.client.get('/health-categories/orthopedic-products/').content.decode('utf-8'))
        self.assertIn('/health-categories/orthopedic-products/', self.client.get('/health-categories/hospital-equipment/').content.decode('utf-8'))

        home_html = self.client.get('/').content.decode('utf-8')
        self.assertIn('/health-categories/hospital-equipment/', home_html)
        self.assertIn('/health-categories/medical-consumables/', home_html)

        sitemap_xml = self.client.get('/sitemap.xml').content.decode('utf-8')
        self.assertIn('/health-categories/hospital-equipment/', sitemap_xml)
        self.assertIn('/health-categories/medical-consumables/', sitemap_xml)

        # Primary canonical URL & primary breadcrumb unchanged; secondary hub pill added
        med_html = self.client.get('/medicines/surgical-mesh-hernia-mesh/').content.decode('utf-8')
        self.assertIn('<link rel="canonical" href="https://prakash-murex.vercel.app/medicines/surgical-mesh-hernia-mesh/">', med_html)
        self.assertIn('Medical Consumables', med_html)
        self.assertIn('Surgical Products', med_html)

        # B2B Wholesale Desk CTA card must use .card-navy (not white .card override) for readable contrast
        he_html = self.client.get('/health-categories/hospital-equipment/').content.decode('utf-8')
        self.assertIn('class="card-navy ', he_html)
        self.assertNotIn('class="card p-5 bg-[#142B45]', he_html)
        self.assertIn('background-color: #12355B;', he_html)
        self.assertIn('class="card-navy-cta ', he_html)
