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
