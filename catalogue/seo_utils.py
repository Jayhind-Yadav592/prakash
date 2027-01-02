"""
SEO utilities for PRC SURGICAL:
- Canonical URL builder (respecting SITE_BASE_URL, clean self-canonicals, ?page=N self-canonicals, filter stripping)
- Dynamic <60 char title & 120-160 char international B2B meta description builders
- Escaped JSON-LD generator (`json.dumps` with `</` escaped cleanly against script injection)
"""

import json
import re
import urllib.parse
from types import SimpleNamespace

from django.conf import settings
from django.templatetags.static import static
from django.utils.safestring import mark_safe

ROBOTS_BLOCKED_PREFIXES = ('/admin/', '/dashboard/', '/search/', '/api/')
BRAND_SUFFIX = ' | PRC SURGICAL'
BANNED_CLAIMS_RE = re.compile(r'\b(best|guaranteed?|cure[sd]?|treats?|#1|iso[\s\-]*13485)\b', re.IGNORECASE)
GA4_ID_RE = re.compile(r'^G-[A-Z0-9]{6,20}$')

BUSINESS_NAME = 'PRC SURGICAL'
BUSINESS_ALTERNATE_NAMES = ['PRC Surgical', 'PRC Surgical Wholesale Distribution', 'prcsurgical.com']
BUSINESS_STREET = 'Ambika Nagar, Wani Ali'
BUSINESS_CITY = 'Bhiwandi'
BUSINESS_STATE = 'Maharashtra'
BUSINESS_PIN = '421308'
BUSINESS_COUNTRY = 'IN'
BUSINESS_ADDRESS_DISPLAY = f'{BUSINESS_STREET}, {BUSINESS_CITY}, {BUSINESS_STATE} – {BUSINESS_PIN}, India'
BUSINESS_SAME_AS = [
    'https://www.linkedin.com/in/prakash-r-choudhary-b3809527b?utm_source=share_via&utm_content=profile&utm_medium=member_android',
    'https://x.com/PRCSURGICAL',
    'https://www.instagram.com/prc__surgical/',
]


def _build_postal_address() -> dict:
    """Return shared verified PostalAddress payload for Organization and LocalBusiness schemas."""
    return {
        '@type': 'PostalAddress',
        'streetAddress': BUSINESS_STREET,
        'addressLocality': BUSINESS_CITY,
        'addressRegion': BUSINESS_STATE,
        'postalCode': BUSINESS_PIN,
        'addressCountry': BUSINESS_COUNTRY,
    }


def get_site_base_url() -> str:
    return getattr(settings, 'SITE_BASE_URL', 'https://prakash-murex.vercel.app').strip().rstrip('/')


def get_site_object():
    """Return lightweight Site-compatible object backed by SITE_BASE_URL (no DB django_site table dependency)."""
    base = get_site_base_url()
    parsed = urllib.parse.urlparse(base)
    return SimpleNamespace(domain=parsed.netloc or 'prakash-murex.vercel.app', name='PRC SURGICAL'), (parsed.scheme or 'https')


def is_robots_disallowed_path(path: str) -> bool:
    clean = path or '/'
    return any(clean.startswith(prefix) for prefix in ROBOTS_BLOCKED_PREFIXES)


def is_preview_request(request) -> bool:
    """Return True only for Vercel/Render preview hosts or preview env deployments."""
    host_only = (request.get_host() or '').split(':')[0].lower() if request else ''
    primary_host = urllib.parse.urlparse(get_site_base_url()).netloc.split(':')[0].lower()
    return (
        getattr(settings, 'VERCEL_ENV', '') == 'preview'
        or bool(getattr(settings, 'RENDER_PREVIEW', False))
        or (
            (host_only.endswith('.vercel.app') or host_only.endswith('.onrender.com'))
            and bool(primary_host)
            and host_only != primary_host
        )
    )


def get_active_ga4_id(request, path: str) -> str:
    """Return validated GA4 Measurement ID only on public non-preview production pages."""
    if getattr(settings, 'DEBUG', False) or is_robots_disallowed_path(path) or is_preview_request(request):
        return ''
    raw = str(getattr(settings, 'GA4_MEASUREMENT_ID', '') or '').strip().upper()
    return raw if GA4_ID_RE.match(raw) else ''


def build_absolute_url(path_or_url: str) -> str:
    """Resolve an absolute HTTPS URL anchored to SITE_BASE_URL unless already https://."""
    if not path_or_url:
        return get_site_base_url() + '/'
    val = str(path_or_url).strip()
    if val.startswith('https://'):
        return val
    if val.startswith('http://'):
        return 'https://' + val[len('http://'):]
    if not val.startswith('/'):
        val = '/' + val
    return f"{get_site_base_url()}{val}"


def build_canonical_url(request) -> str:
    """
    Build canonical URL anchored to SITE_BASE_URL:
    - Returns '' for /admin/, /dashboard/, /search/, /api/ (handled via robots.txt Disallow).
    - Strips filter/view/tracking params (?form=, ?manufacturer=, ?view=, utm_*, etc.).
    - Preserves ?page=N (N >= 2) as self-canonical on unfiltered paginated listings (no rel=prev/next).
    """
    if request is None:
        return ''
    path = request.path or '/'
    if is_robots_disallowed_path(path):
        return ''

    has_filters = bool(
        request.GET.get('form', '').strip()
        or request.GET.get('manufacturer', '').strip()
        or request.GET.get('q', '').strip()
    )
    raw_page = request.GET.get('page', '').strip()
    if not has_filters and raw_page.isdigit():
        page_num = int(raw_page)
        if page_num >= 2:
            return f"{get_site_base_url()}{path}?page={page_num}"

    return f"{get_site_base_url()}{path}"


def _clean_text(text: str) -> str:
    return re.sub(r'\s+', ' ', (text or '')).strip()


def _neutralize_banned_claims(text: str) -> str:
    """Ensure dynamic DB text used inside meta tags/descriptions excludes prohibited marketing/health claims."""
    cleaned = BANNED_CLAIMS_RE.sub('', _clean_text(text))
    return re.sub(r'\s{2,}', ' ', cleaned).strip(' ,;:-')


def fit_title(primary: str, max_len: int = 60) -> str:
    """Format '<Primary keyword> | PRC SURGICAL' strictly within 60 characters."""
    p = _clean_text(primary)
    if len(p) + len(BRAND_SUFFIX) <= max_len:
        return f"{p}{BRAND_SUFFIX}"
    budget = max_len - len(BRAND_SUFFIX)
    words = p.split(' ')
    out = ''
    for w in words:
        candidate = f"{out} {w}".strip()
        if len(candidate) <= budget:
            out = candidate
        else:
            break
    if not out:
        out = p[:budget].rstrip()
    return f"{out}{BRAND_SUFFIX}"


def fit_meta_description(text: str, filler_pool=None, min_len: int = 120, max_len: int = 160) -> str:
    """Produce a natural 120-160 character meta description trimmed cleanly on word boundaries."""
    desc = _neutralize_banned_claims(text)
    if filler_pool is None:
        filler_pool = [
            'Bulk B2B export supply for licensed international importers, distributors, and hospitals.',
            'Sourced from WHO-GMP certified manufacturers in India.',
        ]

    for extra in filler_pool:
        if len(desc) >= min_len:
            break
        if desc and not desc.endswith(('.', '!', '?')):
            desc = desc + '.'
        desc = f"{desc} {extra}".strip()

    if len(desc) > max_len:
        trimmed = desc[: max_len - 1].rsplit(' ', 1)[0].rstrip(' ,;:-')
        if not trimmed.endswith('.'):
            trimmed += '.'
        if len(trimmed) > max_len:
            trimmed = trimmed[:max_len].rstrip()
        desc = trimmed

    short_pads = [
        'Bulk B2B export supply for global importers.',
        'WHO-GMP certified supply.',
        'Export inquiries open.',
    ]
    for pad in short_pads:
        if len(desc) >= min_len:
            break
        base = desc.rstrip('.') + '.'
        if len(base) + 1 + len(pad) <= max_len:
            desc = f"{base} {pad}"
    return desc


def build_medicine_seo(medicine) -> dict:
    """Build Phase 2 SEO metadata for Medicine detail pages."""
    name = _clean_text(medicine.name)
    strength = _clean_text(medicine.strength)
    base_name = f"{name} {strength}".strip() if strength and strength.lower() not in name.lower() else name

    for suffix in (' Wholesale Supplier', ' Supplier', ''):
        candidate = f"{base_name}{suffix}"
        if len(candidate) + len(BRAND_SUFFIX) <= 60:
            title = f"{candidate}{BRAND_SUFFIX}"
            break
    else:
        title = fit_title(base_name, 60)

    salt = _clean_text(medicine.generic_name)
    form_label = _clean_text(medicine.form or 'formulation')
    mfg_name = _clean_text(medicine.manufacturer.name if medicine.manufacturer else 'reputed manufacturers')
    cat_name = _clean_text(medicine.category.name if medicine.category else 'pharmaceutical')

    parts = [f"{base_name} ({salt})" if salt and salt.lower() not in base_name.lower() else base_name]
    lead = f"Wholesale {parts[0]} {form_label.lower()} from {mfg_name} ({cat_name})."
    lead = re.sub(r'\s+', ' ', lead)

    fillers = [
        'Bulk export supply for international importers, distributors, and hospitals worldwide.',
        'Documentation and batch COA available on B2B inquiry.',
    ]
    description = fit_meta_description(lead, filler_pool=fillers)

    img_rel = medicine.get_display_image_url
    if img_rel:
        og_image = build_absolute_url(img_rel)
    elif medicine.category:
        og_image = build_absolute_url(medicine.category.get_image_url())
    else:
        og_image = build_absolute_url(static('branding/wide_product_range.jpg'))

    return {
        'seo_title': title,
        'seo_description': description,
        'seo_og_image': og_image,
        'seo_og_type': 'product',
    }


CATEGORY_HUB_OVERRIDES = {
    'hospital-equipment': {
        'base_title': 'Hospital Equipment Wholesale Exporter',
        'page_title': 'Hospital Equipment Exporter',
        'description': 'Bulk hospital beds, medical air mattresses, wheelchairs, walkers, crutches, CPM & suction machines supplied from India for B2B buyers.',
        'h1': 'Hospital Equipment & Patient Mobility Supplies for Bulk Export',
        'intro': 'Browse wholesale hospital beds, alternating air mattresses, CPM machines, suction units, wheelchairs, medical walkers, crutches, and walking canes for international hospital procurement and medical distribution.',
        'cross_hub_slug': 'orthopedic-products',
        'cross_hub_name': 'Orthopedic Products',
        'cross_hub_cta': 'Explore Orthopedic Braces & Trauma Supports',
    },
    'medical-consumables': {
        'base_title': 'Medical Consumables Wholesale Supplier',
        'page_title': 'Medical Consumables Supplier',
        'description': 'Bulk sterile latex gloves, ET tubes, airway & breathing circuits, catheters, drainage & urine bags, surgical drapes, and casting supplies.',
        'h1': 'Bulk Medical Consumables & Hospital Disposables',
        'intro': 'Browse wholesale sterile surgical latex gloves, SMS surgical drapes, polypropylene hernia mesh, airway tubes, breathing circuits, suction catheters, drainage systems, and orthopedic casting rolls for licensed global buyers.',
        'cross_hub_slug': 'surgical-products',
        'cross_hub_name': 'Surgical Products',
        'cross_hub_cta': 'Explore Surgical Instruments & Sutures',
    },
    'surgical-products': {
        'base_title': 'Surgical Instruments & Sutures Exporter',
        'page_title': 'Surgical Instruments Exporter',
        'description': 'Wholesale surgical forceps, scissors, needle holders, scalpels, absorbable & non-absorbable sutures, and skin staplers for global buyers.',
        'h1': 'Surgical Products, Instruments & Sutures for Global Procurement',
        'intro': 'Wholesale surgical instruments, forceps, scissors, needle holders, scalpels, absorbable and non-absorbable sutures, and skin staplers supplied from India to licensed hospital and distributor buyers.',
        'cross_hub_slug': 'medical-consumables',
        'cross_hub_name': 'Medical Consumables',
        'cross_hub_cta': 'Explore Sterile Medical Consumables & Airway Disposables',
    },
    'orthopedic-products': {
        'base_title': 'Orthopedic Braces & Implants Wholesaler',
        'page_title': 'Orthopedic Products Wholesaler',
        'description': 'Wholesale orthopedic cervical collars, hinged knee braces, lumbar belts, wrist splints, arm slings, and trauma kits for global distributors.',
        'h1': 'Orthopedic Braces, Supports & Surgical Kits',
        'intro': 'Wholesale cervical collars, hinged knee braces, lumbar support belts, wrist splints, clavicular braces, orthopedic bone cement, and trauma kits for international medical distributors and hospitals.',
        'cross_hub_slug': 'hospital-equipment',
        'cross_hub_name': 'Hospital Equipment',
        'cross_hub_cta': 'Explore Hospital Beds, Wheelchairs & Mobility Equipment',
    },
}


def build_category_seo(category, page_num: int = None) -> dict:
    """Build Phase 2 / 4B SEO metadata for Health Category pages."""
    name = _clean_text(category.name)
    slug = (getattr(category, 'slug', '') or '').lower()
    page_suffix = f" (Page {page_num})" if page_num and page_num >= 2 else ''
    hub = CATEGORY_HUB_OVERRIDES.get(slug)

    if hub:
        title_base = f"{hub['page_title']}{page_suffix}" if page_suffix else hub['base_title']
        title = fit_title(title_base, 60)
        if page_suffix:
            description = fit_meta_description(f"Page {page_num}: {hub['description']}")
        else:
            description = fit_meta_description(hub['description'])
        return {
            'seo_title': title,
            'seo_description': description,
            'seo_h1': hub['h1'],
            'seo_intro': hub['intro'],
            'cross_hub_slug': hub['cross_hub_slug'],
            'cross_hub_name': hub['cross_hub_name'],
            'cross_hub_cta': hub['cross_hub_cta'],
            'seo_og_image': build_absolute_url(category.get_image_url()),
            'seo_og_type': 'website',
        }

    for label in (f"{name} Wholesale Supplier{page_suffix}", f"{name} Exporter{page_suffix}", f"{name}{page_suffix}"):
        if len(label) + len(BRAND_SUFFIX) <= 60:
            title = f"{label}{BRAND_SUFFIX}"
            break
    else:
        title = fit_title(f"{name}{page_suffix}", 60)

    raw_desc = _neutralize_banned_claims(category.description)
    lead = (
        f"Bulk {name} formulations supplied to international importers, hospitals, and distributors worldwide."
    )
    if raw_desc and len(raw_desc) <= 95:
        lead = f"{raw_desc}. Bulk {name} supply for licensed global importers and hospitals."
    elif page_num and page_num >= 2:
        lead = f"Page {page_num} of bulk {name} wholesale formulations for licensed international importers and hospitals."

    description = fit_meta_description(lead)
    return {
        'seo_title': title,
        'seo_description': description,
        'seo_og_image': build_absolute_url(category.get_image_url()),
        'seo_og_type': 'website',
    }


def build_condition_seo(category, condition, page_num: int = None) -> dict:
    """Build Phase 2 SEO metadata for Health Condition sub-pages."""
    cname = _clean_text(condition.name)
    cat_name = _clean_text(category.name)
    page_suffix = f" (Page {page_num})" if page_num and page_num >= 2 else ''
    for label in (f"{cname} Export Supply{page_suffix}", f"{cname}{page_suffix}"):
        if len(label) + len(BRAND_SUFFIX) <= 60:
            title = f"{label}{BRAND_SUFFIX}"
            break
    else:
        title = fit_title(f"{cname}{page_suffix}", 60)

    lead = f"Wholesale {cname} products under {cat_name} supplied from India to licensed international buyers and hospital procurement desks."
    if page_num and page_num >= 2:
        lead = f"Page {page_num}: wholesale {cname} ({cat_name}) formulations supplied for international importers and hospital buyers."
    return {
        'seo_title': title,
        'seo_description': fit_meta_description(lead),
        'seo_og_image': build_absolute_url(category.get_image_url()),
        'seo_og_type': 'website',
    }


STATIC_PAGE_SEO = {
    'home': (
        'PRC SURGICAL | Medical & Surgical Supplies Wholesaler India',
        'PRC SURGICAL is a medical and surgical supplies wholesaler in Bhiwandi, India exporting bulk medicines and hospital consumables to licensed global buyers.',
        'branding/wide_product_range.jpg',
    ),
    'medicines': (
        'Bulk Medicine Supplier & Wholesale Catalog | PRC SURGICAL',
        'Browse PRC SURGICAL bulk medicine catalog for international importers, distributors, and hospitals, sourced from WHO-GMP certified manufacturers.',
        'branding/wide_product_range.jpg',
    ),
    'categories': (
        'Therapeutic Categories Bulk Export Supply | PRC SURGICAL',
        'Explore therapeutic medicine categories and surgical product lines supplied in bulk from India to licensed global importers and hospital buyers.',
        'branding/health_categories_hero.jpg',
    ),
    'about': (
        'About Wholesale Pharmaceutical Exporter | PRC SURGICAL',
        'Learn about PRC SURGICAL, an IEC registered merchant exporter in India supplying bulk medicines and surgical equipment to global B2B importers.',
        'branding/about-pharma-hero.jpg',
    ),
    'quality_standards': (
        'WHO-GMP Quality & Export Compliance | PRC SURGICAL',
        'Review PRC SURGICAL export quality standards: batch COA documentation, cold-chain protocols, and medicines sourced from WHO-GMP certified manufacturers.',
        'branding/gmp_certified.jpg',
    ),
    'contact': (
        'Bulk Medicine Export Inquiry & Contact | PRC SURGICAL',
        'Contact the PRC SURGICAL export desk for bulk pharmaceutical quotes, export dossiers, container quotations, and hospital procurement documentation.',
        'branding/contact-pharma-hero.jpg',
    ),
    'faq': (
        'International Pharma Export FAQs | PRC SURGICAL',
        'Answers for international B2B medicine importers on MOQs, air and sea freight, Certificate of Analysis (COA), licensing, and export documentation.',
        'branding/wide_product_range.jpg',
    ),
    'privacy_policy': (
        'Privacy Policy & B2B Data Protection | PRC SURGICAL',
        'Read the PRC SURGICAL privacy policy detailing how wholesale pharmaceutical buyer inquiries, business contact details, and compliance records are handled.',
        'branding/wide_product_range.jpg',
    ),
    'terms_conditions': (
        'Export Terms & Conditions of Supply | PRC SURGICAL',
        'Review standard B2B export terms and conditions governing bulk pharmaceutical quotations, international shipping, and regulatory responsibilities.',
        'branding/wide_product_range.jpg',
    ),
    'disclaimer': (
        'Regulatory & Product Info Disclaimer | PRC SURGICAL',
        'Read the PRC SURGICAL B2B regulatory disclaimer regarding wholesale pharmaceutical catalog information for licensed importers and medical institutions.',
        'branding/wide_product_range.jpg',
    ),
}


def build_static_seo(page_key: str, page_num: int = None) -> dict:
    """Return guaranteed <=60-char title, 120-160 char meta description, and absolute OG metadata for static pages."""
    title, desc, img_rel = STATIC_PAGE_SEO[page_key]
    if page_key == 'medicines' and page_num and page_num >= 2:
        title = fit_title(f"Bulk Medicine Catalog (Page {page_num})", 60)
        desc = fit_meta_description(
            f"Browse page {page_num} of the PRC SURGICAL bulk medicine export catalog for licensed international importers, distributors, and hospital buyers."
        )
    else:
        desc = fit_meta_description(desc)
    return {
        'seo_title': title[:60],
        'seo_description': desc,
        'seo_og_image': build_absolute_url(static(img_rel)),
        'seo_og_type': 'website',
    }


def safe_json_ld(payload: dict) -> str:
    """Serialize JSON-LD strictly via json.dumps and escape `<`/`>`/`&` to prevent script tag breakout."""
    raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
    escaped = raw.replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    return mark_safe(escaped)


def build_breadcrumb_json_ld(crumbs: list) -> str:
    """Build valid schema.org BreadcrumbList JSON-LD matching visible breadcrumb items [(label, url_path)]."""
    elements = []
    for idx, (name, item_path) in enumerate(crumbs, start=1):
        entry = {
            '@type': 'ListItem',
            'position': idx,
            'name': _clean_text(name),
        }
        if item_path:
            entry['item'] = build_absolute_url(item_path)
        elements.append(entry)
    return safe_json_ld({
        '@context': 'https://schema.org',
        '@type': 'BreadcrumbList',
        'itemListElement': elements,
    })


def build_collection_json_ld(name: str, description: str, page_path: str, items: list) -> str:
    """Build CollectionPage + ItemList JSON-LD for catalog, category, and condition listing pages."""
    list_elements = []
    for idx, (item_name, item_path) in enumerate(items, start=1):
        list_elements.append({
            '@type': 'ListItem',
            'position': idx,
            'name': _clean_text(item_name),
            'url': build_absolute_url(item_path),
        })
    return safe_json_ld({
        '@context': 'https://schema.org',
        '@type': 'CollectionPage',
        'name': _clean_text(name),
        'description': _neutralize_banned_claims(description),
        'url': build_absolute_url(page_path),
        'mainEntity': {
            '@type': 'ItemList',
            'numberOfItems': len(list_elements),
            'itemListElement': list_elements,
        },
    })


def build_medicine_json_ld(medicine) -> str:
    """Build minimal factual Product JSON-LD (explicitly no offers, price, or aggregateRating)."""
    med_seo = build_medicine_seo(medicine)
    raw_desc = _neutralize_banned_claims(medicine.overview or medicine.description or '')
    if not raw_desc:
        raw_desc = med_seo['seo_description']

    payload = {
        '@context': 'https://schema.org',
        '@type': 'Product',
        'name': _clean_text(medicine.name),
        'description': raw_desc[:500],
        'url': build_absolute_url(f'/medicines/{medicine.slug}/'),
        'image': [med_seo['seo_og_image']],
        'sku': medicine.slug,
    }
    if medicine.category:
        payload['category'] = _clean_text(medicine.category.name)
    if medicine.manufacturer:
        mfg = _clean_text(medicine.manufacturer.name)
        payload['brand'] = {'@type': 'Brand', 'name': mfg}
        payload['manufacturer'] = {'@type': 'Organization', 'name': mfg}

    props = []
    for label, val in (
        ('Dosage Form', medicine.form),
        ('Strength', medicine.strength),
        ('Generic Salt', medicine.generic_name),
        ('Pack Size', medicine.pack_size),
    ):
        clean_val = _clean_text(val)
        if clean_val:
            props.append({'@type': 'PropertyValue', 'name': label, 'value': clean_val})
    if props:
        payload['additionalProperty'] = props

    return safe_json_ld(payload)


def build_faq_json_ld(qa_pairs: list) -> str:
    """Build FAQPage JSON-LD only when non-empty visible Q&A pairs exist."""
    main_entity = []
    for q, a in qa_pairs:
        cq = _clean_text(q)
        ca = _clean_text(a)
        if cq and ca:
            main_entity.append({
                '@type': 'Question',
                'name': cq,
                'acceptedAnswer': {
                    '@type': 'Answer',
                    'text': ca,
                },
            })
    if not main_entity:
        return ''
    return safe_json_ld({
        '@context': 'https://schema.org',
        '@type': 'FAQPage',
        'mainEntity': main_entity,
    })


def extract_medicine_faq_pairs(medicine) -> list:
    """Extract real Q&A pairs from medicine.faqs JSONField without fabricating defaults."""
    raw = getattr(medicine, 'faqs', None)
    if not isinstance(raw, list):
        return []
    pairs = []
    for item in raw:
        if isinstance(item, dict):
            q = _clean_text(item.get('question') or item.get('q') or '')
            a = _neutralize_banned_claims(item.get('answer') or item.get('a') or '')
            if q and a:
                pairs.append((q, a))
    return pairs


SITE_EXPORT_FAQS = [
    (
        'Who can order from this website?',
        'This website is intended exclusively for international buyers — licensed pharmacies, hospitals, clinics, and authorised distributors in their own country — seeking to import pharmaceutical and hospital products from India. We do not accept domestic orders within India through this website, and we do not sell to individual consumers.',
    ),
    (
        'What products does PRC Surgical export?',
        'We export a wide range of pharmaceutical and hospital products, including injections, tablets, surgical instruments, hospital beds, hospital machinery, and home care products, sourced from reputed Indian manufacturers.',
    ),
    (
        'How do I place an order?',
        'Submit an inquiry through our website, email, or WhatsApp with your business details, the products you require, and the quantity. Our team will verify your eligibility and send a formal quotation before confirming the order.',
    ),
    (
        'Is there a minimum order quantity (MOQ)?',
        'Minimum order quantities vary by product and are confirmed in the quotation shared with you. Please share your required quantities when submitting an inquiry so we can advise accordingly.',
    ),
    (
        'What payment methods do you accept?',
        'All payments are accepted via bank/wire transfer on a full-advance basis, prior to dispatch. Transactions are ordinarily conducted in US Dollars or another mutually agreed currency; wire transfer charges are borne by the buyer.',
    ),
    (
        'Do I need a license to buy from PRC Surgical?',
        "Yes. Buyers are expected to hold a valid business registration and, where applicable, the appropriate import license in their own country. It remains the buyer's responsibility to ensure the products can be lawfully imported and used under their country's drug regulatory rules.",
    ),
    (
        'How long does delivery take?',
        'Delivery timelines vary by destination country, depending on logistics, shipping routes, and customs procedures at both ends. Estimated timelines are shared along with your quotation.',
    ),
    (
        'Who is responsible for customs clearance and import duties?',
        "PRC Surgical provides the commercial invoice, packing list, and certificate of origin for each shipment. Import licenses, customs duties, and any other requirements in the destination country are the buyer's responsibility.",
    ),
    (
        "Are the products approved by my country's drug regulatory authority (e.g., FDA)?",
        "Product listings on our website are for general information only and do not warrant regulatory approval in any specific country. Buyers must independently verify that a product is permitted for import and use under the rules of their own country's drug regulatory authority.",
    ),
    (
        'What quality documentation do you provide?',
        'Each shipment is accompanied by a Certificate of Analysis (COA) and batch details, and products carry a minimum remaining shelf life as mutually agreed before dispatch.',
    ),
    (
        'What if I receive a defective product or wrong molecule?',
        "Any manufacturing defect, incorrect molecule, or composition issue is the responsibility of the product's manufacturer, not PRC Surgical. We will cooperate by sharing available documentation (batch details, COA) to support your claim with the manufacturer.",
    ),
    (
        'What happens once the goods leave India?',
        "PRC Surgical's responsibility ends once the goods clear Indian export customs. Any delay, loss, damage, or customs issue in the destination country thereafter is not PRC Surgical's responsibility.",
    ),
    (
        'Can I cancel my order after payment?',
        'Orders cannot be cancelled once advance payment has been received, except by mutual written agreement, in which case costs already incurred may be deducted.',
    ),
    (
        'Can I request samples before placing a bulk order?',
        'Product samples can be arranged for export quantities on request, subject to applicable sample and shipping charges depending on the product.',
    ),
    (
        'How long is a quotation valid?',
        'Quotations are valid for 7–15 days from the date of issue, as prices are subject to currency and raw material cost fluctuations. A fresh quotation will be issued if the validity period lapses.',
    ),
    (
        'Do you handle temperature-sensitive (cold-chain) products?',
        'Yes. Cold-chain and temperature-sensitive products are shipped following standard pharmaceutical handling protocols; please mention any such requirement at the time of inquiry.',
    ),
    (
        'Do you export to all countries?',
        'We export to most countries, subject to applicable Indian export regulations and any restrictions on the destination country. Please share your country and product requirement so we can confirm.',
    ),
    (
        'What documents should I provide as a buyer?',
        'Buyers are typically required to share their business registration, import license (where applicable), and shipping details before an order is confirmed.',
    ),
    (
        'How quickly do you respond to inquiries?',
        'We typically respond to inquiries within 24 hours of receipt.',
    ),
    (
        'How can I contact PRC Surgical?',
        f'You can reach us directly via email at info@prcsurgical.com or via phone/WhatsApp at +91 95293 97379. Our registered business address is {BUSINESS_ADDRESS_DISPLAY}.',
    ),
]


def build_website_json_ld() -> str:
    """Build homepage-only WebSite JSON-LD supporting Google site name selection and SearchAction."""
    base_url = get_site_base_url()
    return safe_json_ld({
        '@context': 'https://schema.org',
        '@type': 'WebSite',
        '@id': base_url + '/#website',
        'name': BUSINESS_NAME,
        'alternateName': BUSINESS_ALTERNATE_NAMES,
        'url': base_url + '/',
        'potentialAction': {
            '@type': 'SearchAction',
            'target': {
                '@type': 'EntryPoint',
                'urlTemplate': base_url + '/medicines/?q={search_term_string}',
            },
            'query-input': 'required name=search_term_string',
        },
    })


def build_local_business_json_ld() -> str:
    """Build WholesaleStore (LocalBusiness) JSON-LD using verified NAP without fabricated claims."""
    base_url = get_site_base_url()
    logo_url = build_absolute_url(static('branding/prc_logo.png'))
    og_image = build_absolute_url(static('branding/wide_product_range.jpg'))
    return safe_json_ld({
        '@context': 'https://schema.org',
        '@type': 'WholesaleStore',
        '@id': base_url + '/#localbusiness',
        'name': BUSINESS_NAME,
        'alternateName': 'PRC Surgical',
        'description': 'Medical and surgical supplies wholesaler and pharmaceutical merchant exporter in Bhiwandi, Maharashtra, India.',
        'url': base_url + '/',
        'logo': logo_url,
        'image': og_image,
        'telephone': '+91-95293-97379',
        'email': 'info@prcsurgical.com',
        'address': _build_postal_address(),
        'sameAs': BUSINESS_SAME_AS,
    })


def seo_context(request):
    """Global SEO template context processor with fast memory caching."""
    from django.core.cache import cache
    from .models import get_catalog_cache_version

    base_url = get_site_base_url()
    path = getattr(request, 'path', '/') or '/'
    ver = get_catalog_cache_version()

    org_cache_key = f'seo_org_json_v{ver}:{base_url}'
    org_json_ld = cache.get(org_cache_key)
    if org_json_ld is None:
        default_logo_url = build_absolute_url(static('branding/prc_logo.png'))
        org_schema = {
            '@context': 'https://schema.org',
            '@type': 'Organization',
            '@id': base_url + '/#organization',
            'name': BUSINESS_NAME,
            'alternateName': 'PRC Surgical Wholesale Distribution',
            'url': base_url + '/',
            'logo': default_logo_url,
            'foundingDate': '2024',
            'founder': {
                '@type': 'Person',
                'name': 'Prakash R Choudhary',
                'jobTitle': 'Chief Executive Officer',
            },
            'address': _build_postal_address(),
            'contactPoint': {
                '@type': 'ContactPoint',
                'telephone': '+91-95293-97379',
                'email': 'info@prcsurgical.com',
                'contactType': 'sales',
                'availableLanguage': ['English'],
            },
            'sameAs': BUSINESS_SAME_AS,
        }
        org_json_ld = safe_json_ld(org_schema)
        cache.set(org_cache_key, org_json_ld, 600)

    default_og_image = build_absolute_url(static('branding/wide_product_range.jpg'))

    reg_cache_key = f'seo_pub_regions_v{ver}'
    published_regions = cache.get(reg_cache_key)
    if published_regions is None:
        try:
            from .models import RegionLandingPage
            published_regions = list(
                RegionLandingPage.objects.filter(is_published=True)
                .only('slug', 'region_name', 'display_order')
                .order_by('display_order', 'region_name')[:10]
            )
            cache.set(reg_cache_key, published_regions, 600)
        except Exception:
            published_regions = []

    return {
        'SITE_BASE_URL': base_url,
        'canonical_url': build_canonical_url(request),
        'is_robots_disallowed': is_robots_disallowed_path(path),
        'ga4_measurement_id': get_active_ga4_id(request, path),
        'default_og_image': default_og_image,
        'org_json_ld': org_json_ld,
        'published_regions': published_regions,
    }
