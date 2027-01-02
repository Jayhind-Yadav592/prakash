import json
from urllib.parse import quote
from django.contrib import messages
from django.contrib.sitemaps.views import sitemap as django_sitemap
from django.middleware.csrf import get_token
from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse, HttpResponse, HttpResponseForbidden
from django.core.paginator import Paginator
from django.db.models import Q, Count
from django.core.cache import cache
from django.views.decorators.http import require_GET, require_http_methods
from django.templatetags.static import static
from django.conf import settings
from .models import Medicine, HealthCategory, HealthCondition, Manufacturer, CategoryImage, RegionLandingPage, get_catalog_cache_version
from .search_engine import execute_smart_search, fast_medicine_catalog_filter, get_catalog_search_index
from .seo_utils import (
    SITE_EXPORT_FAQS,
    build_breadcrumb_json_ld,
    build_category_seo,
    build_collection_json_ld,
    build_condition_seo,
    build_faq_json_ld,
    build_local_business_json_ld,
    build_medicine_json_ld,
    build_medicine_seo,
    build_static_seo,
    build_website_json_ld,
    extract_medicine_faq_pairs,
    fit_meta_description,
    fit_title,
    get_site_base_url,
)
from .notifications import dispatch_contact_inquiry_notifications, send_inquiry_email
from .security_utils import (
    api_json_error,
    check_contact_spam_submission,
    check_rate_limit,
    generate_contact_form_token,
    get_client_ip,
    get_user_role,
    log_security_event,
    sanitize_search_query,
    validate_contact_payload,
)

def get_categories_with_counts():
    """Retrieve all categories with pre-computed item counts in a single query, cached for fast response."""
    cached = cache.get('categories_with_counts')
    if cached is not None:
        return cached

    categories = list(HealthCategory.objects.all())
    # Single batch query to count CategoryImages per category
    img_counts = dict(
        CategoryImage.objects.filter(is_active=True)
        .values('category_id')
        .annotate(c=Count('id'))
        .values_list('category_id', 'c')
    )
    # Single batch query to count Medicines per primary category
    med_counts = dict(
        Medicine.objects.filter(is_active=True)
        .values('category_id')
        .annotate(c=Count('id'))
        .values_list('category_id', 'c')
    )

    for cat in categories:
        count = img_counts.get(cat.id) or med_counts.get(cat.id) or 5
        cat._item_count = count

    categories.sort(key=lambda c: getattr(c, '_item_count', 0), reverse=True)
    cache.set('categories_with_counts', categories, 600)
    return categories

def get_site_stats():
    """Retrieve site totals cached in memory."""
    cached = cache.get('site_stats')
    if cached is not None:
        return cached
    stats = {
        'sku_count': Medicine.objects.filter(is_active=True).count(),
        'manufacturer_count': Manufacturer.objects.filter(medicines__isnull=False).distinct().count(),
        'category_count': HealthCategory.objects.count(),
    }
    cache.set('site_stats', stats, 600)
    return stats

def get_active_manufacturers():
    """Retrieve active manufacturers with pre-annotated medicine counts in 1 single query, cached in memory."""
    cached = cache.get('active_manufacturers_annotated')
    if cached is not None:
        return cached
    mfg_list = list(
        Manufacturer.objects.filter(medicines__isnull=False)
        .annotate(medicine_count=Count('medicines', filter=Q(medicines__is_active=True), distinct=True))
        .filter(medicine_count__gt=0)
        .order_by('name')
    )
    cache.set('active_manufacturers_annotated', mfg_list, 600)
    return mfg_list

def get_active_forms():
    """Retrieve distinct medicine dosage forms cached in memory."""
    cached = cache.get('active_forms')
    if cached is not None:
        return cached
    forms = [f for f in Medicine.objects.values_list('form', flat=True).distinct() if f]
    cache.set('active_forms', forms, 600)
    return forms

def get_all_gallery_medicines():
    """Retrieve all active medicine image assets with linked medicines cached in memory for the horizontal gallery."""
    cached = cache.get('all_gallery_medicines')
    if cached is not None:
        return cached
    images = list(
        CategoryImage.objects.filter(is_active=True)
        .select_related('medicine', 'medicine__manufacturer', 'category')
        .order_by('file_name')
    )
    cache.set('all_gallery_medicines', images, 600)
    return images

def _resolve_hero_cta(slug, fallback='/medicines/'):
    """Return live category URL when present in DB, otherwise a guaranteed 200 OK fallback."""
    try:
        if HealthCategory.objects.filter(slug=slug).exists():
            return f'/health-categories/{slug}/'
    except Exception:
        pass
    return fallback


def _cache_public_response(request, response, seconds: int = 60):
    """Add browser/CDN caching headers strictly for anonymous read-only public HTML GET responses (never CSRF/auth)."""
    if (
        request.method == 'GET'
        and getattr(response, 'status_code', None) == 200
        and settings.SESSION_COOKIE_NAME not in request.COOKIES
        and b'csrfmiddlewaretoken' not in getattr(response, 'content', b'')
    ):
        response.setdefault('Cache-Control', f'public, max-age={seconds}, stale-while-revalidate={seconds * 5}')
    return response


def get_hero_slides():
    """Returns 4 cohesive deep royal-blue healthcare & surgical hero slides, cached in memory."""
    ver = get_catalog_cache_version()
    cache_key = f'hero_slides_v{ver}'
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    slides = [
        {
            'id': 'surgical-instruments',
            'name': 'Surgical Instruments and Disposables',
            'slug': 'surgical-products',
            'generic_name': 'Precision Instruments, Sutures & Sterile Disposables',
            'category_badge': 'SURGICAL CARE SOLUTIONS',
            'headline_line1': 'SURGICAL INSTRUMENTS AND',
            'headline_line2': 'DISPOSABLES',
            'tagline': 'Surgical Instruments and Disposables',
            'description': 'Precision-made instruments, sutures and disposables for hospitals, distributors and importers worldwide.',
            'cta_label': 'Explore Our Range',
            'accent_color': '#094596',
            'bg_color': '#062D73',
            'image_webp_960': static('branding/hero/surgical_instruments_960.webp'),
            'image_webp_1920': static('branding/hero/surgical_instruments_1920.webp'),
            'image_webp': static('branding/hero/surgical_instruments.webp'),
            'image_jpg': static('branding/hero/surgical_instruments.jpg'),
            'cta_url': _resolve_hero_cta('surgical-products', '/health-categories/'),
        },
        {
            'id': 'orthopedic-supports',
            'name': 'Orthopedic Braces and Supports',
            'slug': 'orthopedic-products',
            'generic_name': 'Hinged Knee Braces, Lumbar Belts & Splints',
            'category_badge': 'ORTHOPEDIC CARE SOLUTIONS',
            'headline_line1': 'ORTHOPEDIC BRACES AND',
            'headline_line2': 'SUPPORTS',
            'tagline': 'Orthopedic Braces and Supports',
            'description': 'We take full measures to understand you and then create a Bracing Plan that suits your needs.',
            'cta_label': 'Explore Our Range',
            'accent_color': '#094596',
            'bg_color': '#062D73',
            'image_webp_960': static('branding/hero/orthopedic_supports_960.webp'),
            'image_webp_1920': static('branding/hero/orthopedic_supports_1920.webp'),
            'image_webp': static('branding/hero/orthopedic_supports.webp'),
            'image_jpg': static('branding/hero/orthopedic_supports.jpg'),
            'cta_url': _resolve_hero_cta('orthopedic-products', '/health-categories/'),
        },
        {
            'id': 'vitamins-supplements',
            'name': 'Premium Vitamins and Dietary Supplements',
            'slug': 'vitamins-supplements',
            'generic_name': 'Multivitamins, Omega-3 & Immune Formulations',
            'category_badge': 'VITAMINS & SUPPLEMENTS',
            'headline_line1': 'PREMIUM VITAMINS AND',
            'headline_line2': 'DIETARY SUPPLEMENTS',
            'tagline': 'Premium Vitamins and Dietary Supplements',
            'description': 'Quality-assured vitamins and supplements for pharmacies, distributors and importers worldwide.',
            'cta_label': 'Explore Our Range',
            'accent_color': '#094596',
            'bg_color': '#062D73',
            'image_webp_960': static('branding/hero/vitamins_supplements_960.webp'),
            'image_webp_1920': static('branding/hero/vitamins_supplements_1920.webp'),
            'image_webp': static('branding/hero/vitamins_supplements.webp'),
            'image_jpg': static('branding/hero/vitamins_supplements.jpg'),
            'cta_url': _resolve_hero_cta('vitamins-supplements', '/health-categories/'),
        },
        {
            'id': 'tablets-injectables',
            'name': 'Quality Tablets and Sterile Injectables',
            'slug': 'injectables',
            'generic_name': 'WHO-GMP Certified Tablets, Vials & Infusions',
            'category_badge': 'PHARMACEUTICAL MANUFACTURING',
            'headline_line1': 'QUALITY TABLETS AND',
            'headline_line2': 'STERILE INJECTABLES',
            'tagline': 'Quality Tablets and Sterile Injectables',
            'description': 'Made at WHO-GMP certified facilities for pharmacies, hospitals, distributors and importers worldwide.',
            'cta_label': 'Explore Our Range',
            'accent_color': '#094596',
            'bg_color': '#062D73',
            'image_webp_960': static('branding/hero/tablets_injectables_960.webp'),
            'image_webp_1920': static('branding/hero/tablets_injectables_1920.webp'),
            'image_webp': static('branding/hero/tablets_injectables.webp'),
            'image_jpg': static('branding/hero/tablets_injectables.jpg'),
            'cta_url': '/medicines/',
        },
    ]
    cache.set(cache_key, slides, 600)
    return slides

def home(request):
    ver = get_catalog_cache_version()
    categories = get_categories_with_counts()[:12]
    all_gallery_medicines = get_all_gallery_medicines()
    hero_slides = get_hero_slides()
    feat_key = f'home_featured_v{ver}'
    featured_medicines = cache.get(feat_key)
    if featured_medicines is None:
        featured_medicines = list(Medicine.objects.filter(
            is_featured=True, is_active=True
        ).select_related('manufacturer', 'category').prefetch_related('category_image_assets', 'images')[:5])
        if not featured_medicines:
            featured_medicines = list(Medicine.objects.filter(
                is_active=True
            ).select_related('manufacturer', 'category').prefetch_related('category_image_assets', 'images')[:5])
        cache.set(feat_key, featured_medicines, 300)
    stats = get_site_stats()
    resp = render(request, 'home.html', {
        'categories': categories,
        'hero_slides': hero_slides,
        'all_gallery_medicines': all_gallery_medicines,
        'featured_medicines': featured_medicines,
        'stats': stats,
        'json_ld_list': [build_website_json_ld(), build_local_business_json_ld()],
        **build_static_seo('home'),
    })
    return _cache_public_response(request, resp, seconds=60)

def medicine_list(request):
    form = sanitize_search_query(request.GET.get('form', ''), max_length=60)
    mfg = sanitize_search_query(request.GET.get('manufacturer', ''), max_length=100)
    q = sanitize_search_query(request.GET.get('q', ''), max_length=100)

    medicines, idx = fast_medicine_catalog_filter(q=q, form=form, manufacturer=mfg)
    active_filters_count = (1 if form else 0) + (1 if mfg else 0) + (1 if q else 0)

    paginator = Paginator(medicines, 12)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    manufacturers = idx['manufacturers']
    forms = idx['forms']
    
    raw_view = request.GET.get('view', 'grid')
    view_type = raw_view if raw_view in ('grid', 'list') else 'grid'
    
    meds_seo = build_static_seo('medicines', page_num=page_obj.number)
    meds_items = [(m.name, f'/medicines/{m.slug}/') for m in page_obj.object_list]
    page_path = '/medicines/' if page_obj.number <= 1 else f'/medicines/?page={page_obj.number}'
    json_ld_list = [
        build_breadcrumb_json_ld([
            ('Home', '/'),
            ('All Medicines', '/medicines/'),
        ]),
        build_collection_json_ld(
            meds_seo['seo_title'],
            meds_seo['seo_description'],
            page_path,
            meds_items,
        ),
    ]
    resp = render(request, 'medicines.html', {
        'page_obj': page_obj,
        'manufacturers': manufacturers,
        'forms': forms,
        'view_type': view_type,
        'active_filters_count': active_filters_count,
        'query': q,
        'json_ld_list': json_ld_list,
        **meds_seo,
    })
    return _cache_public_response(request, resp, seconds=60)

def medicine_detail(request, slug):
    ver = get_catalog_cache_version()
    cache_key = f'med_detail_v{ver}:{slug}'
    base_context = cache.get(cache_key)
    if base_context is None:
        medicine = get_object_or_404(
            Medicine.objects.select_related('manufacturer', 'category', 'subcategory').prefetch_related('category_image_assets', 'images', 'categories', 'conditions'),
            slug=slug, is_active=True
        )

        # Query distinct real-image medicines from the same category
        category_filter = Q()
        if medicine.category:
            category_filter = Q(category=medicine.category) | Q(categories=medicine.category)
        elif medicine.categories.exists():
            category_filter = Q(categories__in=medicine.categories.all())

        # Prioritize related medicines that have their own unique distinct image asset
        related_medicines = list(
            Medicine.objects.filter(
                category_filter,
                is_active=True,
                category_image_assets__isnull=False
            ).exclude(id=medicine.id).select_related('manufacturer', 'category').prefetch_related('category_image_assets', 'images').distinct()[:4]
        )

        # If fewer than 4, fill with other medicines in category
        if len(related_medicines) < 4:
            needed = 4 - len(related_medicines)
            already_ids = [m.id for m in related_medicines] + [medicine.id]
            extras = Medicine.objects.filter(
                category_filter,
                is_active=True
            ).exclude(id__in=already_ids).select_related('manufacturer', 'category').prefetch_related('category_image_assets', 'images').distinct()[:needed]
            related_medicines.extend(list(extras))

        crumbs = [('Home', '/'), ('Medicines', '/medicines/')]
        if medicine.category:
            crumbs.append((medicine.category.name, f'/health-categories/{medicine.category.slug}/'))
        crumbs.append((medicine.name, f'/medicines/{medicine.slug}/'))
        json_ld_list = [
            build_breadcrumb_json_ld(crumbs),
            build_medicine_json_ld(medicine),
        ]
        faq_pairs = extract_medicine_faq_pairs(medicine)
        if faq_pairs:
            json_ld_list.append(build_faq_json_ld(faq_pairs))

        base_context = {
            'medicine': medicine,
            'related_medicines': related_medicines,
            'json_ld_list': json_ld_list,
            'seo_noindex': not medicine.is_indexable,
            **build_medicine_seo(medicine),
        }
        cache.set(cache_key, base_context, 300)
    else:
        medicine = base_context['medicine']

    if request.method == 'POST':
        return _process_contact_inquiry(
            request,
            'medicine_detail.html',
            base_context,
            f'/medicines/{medicine.slug}/#product-inquiry-section',
        )

    return render(request, 'medicine_detail.html', {
        'contact_ts': generate_contact_form_token(),
        **base_context,
    })

def category_list(request):
    categories = get_categories_with_counts()
    cats_seo = build_static_seo('categories')
    cat_items = [(c.name, f'/health-categories/{c.slug}/') for c in categories]
    json_ld_list = [
        build_breadcrumb_json_ld([
            ('Home', '/'),
            ('Health Categories', '/health-categories/'),
        ]),
        build_collection_json_ld(
            cats_seo['seo_title'],
            cats_seo['seo_description'],
            '/health-categories/',
            cat_items,
        ),
    ]
    resp = render(request, 'categories.html', {
        'categories': categories,
        'json_ld_list': json_ld_list,
        **cats_seo,
    })
    return _cache_public_response(request, resp, seconds=60)

def _get_category_conditions(category):
    """Return category conditions annotated with active medicine counts, omitting empty conditions."""
    conditions = list(category.conditions.all().order_by('name'))
    if not conditions:
        return []
    cond_ids = [c.id for c in conditions]
    m2m_pairs = set(
        Medicine.objects.filter(conditions__id__in=cond_ids, is_active=True)
        .values_list('conditions__id', 'id')
    )
    fk_pairs = set(
        Medicine.objects.filter(subcategory_id__in=cond_ids, is_active=True)
        .values_list('subcategory_id', 'id')
    )
    counts = {}
    for cid, mid in (m2m_pairs | fk_pairs):
        if cid is not None:
            counts[cid] = counts.get(cid, 0) + 1
    active_conditions = []
    for c in conditions:
        c.med_count = counts.get(c.id, 0)
        if c.med_count > 0:
            active_conditions.append(c)
    return active_conditions

def category_detail(request, slug):
    category = get_object_or_404(HealthCategory, slug=slug)
    conditions = _get_category_conditions(category)
    medicines = Medicine.objects.filter(
        Q(category=category) | Q(categories=category),
        is_active=True
    ).select_related('manufacturer', 'category').prefetch_related('category_image_assets', 'images').distinct().order_by('name')
    
    paginator = Paginator(medicines, 24)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    all_categories = get_categories_with_counts()
    
    cat_seo = build_category_seo(category, page_num=page_obj.number)
    cat_path = f'/health-categories/{category.slug}/'
    cat_page_path = cat_path if page_obj.number <= 1 else f'{cat_path}?page={page_obj.number}'
    cat_med_items = [(m.name, f'/medicines/{m.slug}/') for m in page_obj.object_list]
    json_ld_list = [
        build_breadcrumb_json_ld([
            ('Home', '/'),
            ('Health Categories', '/health-categories/'),
            (category.name, cat_path),
        ]),
        build_collection_json_ld(
            cat_seo['seo_title'],
            cat_seo['seo_description'],
            cat_page_path,
            cat_med_items,
        ),
    ]
    resp = render(request, 'category_detail.html', {
        'category': category,
        'conditions': conditions,
        'page_obj': page_obj,
        'all_categories': all_categories,
        'json_ld_list': json_ld_list,
        **cat_seo,
    })
    return _cache_public_response(request, resp, seconds=60)

def category_detail_redirect(request, slug):
    """Gracefully redirect old /category/<slug>/ URLs to /health-categories/<slug>/"""
    return redirect('catalogue:category_detail', slug=slug, permanent=True)
    
def condition_detail(request, category_slug, condition_slug):
    category = get_object_or_404(HealthCategory, slug=category_slug)
    condition = get_object_or_404(HealthCondition, slug=condition_slug, category=category)
    medicines = Medicine.objects.filter(
        Q(conditions=condition) | Q(subcategory=condition),
        is_active=True
    ).select_related('manufacturer', 'category').prefetch_related('category_image_assets', 'images').distinct().order_by('name')
    
    paginator = Paginator(medicines, 24)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    all_categories = get_categories_with_counts()
    
    cond_seo = build_condition_seo(category, condition, page_num=page_obj.number)
    cat_path = f'/health-categories/{category.slug}/'
    cond_path = f'/health-categories/{category.slug}/{condition.slug}/'
    cond_page_path = cond_path if page_obj.number <= 1 else f'{cond_path}?page={page_obj.number}'
    cond_med_items = [(m.name, f'/medicines/{m.slug}/') for m in page_obj.object_list]
    json_ld_list = [
        build_breadcrumb_json_ld([
            ('Home', '/'),
            ('Health Categories', '/health-categories/'),
            (category.name, cat_path),
            (condition.name, cond_path),
        ]),
        build_collection_json_ld(
            cond_seo['seo_title'],
            cond_seo['seo_description'],
            cond_page_path,
            cond_med_items,
        ),
    ]
    resp = render(request, 'category_detail.html', {
        'category': category,
        'condition': condition,
        'conditions': _get_category_conditions(category),
        'page_obj': page_obj,
        'all_categories': all_categories,
        'json_ld_list': json_ld_list,
        **cond_seo,
    })
    return _cache_public_response(request, resp, seconds=60)

def search(request):
    query = sanitize_search_query(request.GET.get('q', ''), max_length=100)
    idx = get_catalog_search_index()

    if query:
        medicines, matched_categories, matched_conditions, meta_info = execute_smart_search(query)
    else:
        medicines = idx['medicines']
        matched_categories = []
        matched_conditions = []
        meta_info = {}

    form = sanitize_search_query(request.GET.get('form', ''), max_length=60)
    mfg = sanitize_search_query(request.GET.get('manufacturer', ''), max_length=100)
    if form or mfg:
        form_l = form.lower() if form else ''
        mfg_l = mfg.lower() if mfg else ''
        medicines = [
            m for m in medicines
            if (not form_l or form_l in m.form_l) and (not mfg_l or mfg_l in m.mfg_l)
        ]

    paginator = Paginator(medicines, 12)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    total_results = page_obj.paginator.count

    return render(request, 'search_results.html', {
        'page_obj': page_obj,
        'query': query,
        'manufacturers': idx['manufacturers'],
        'forms': idx['forms'],
        'total_results': total_results,
        'matched_categories': matched_categories,
        'matched_conditions': matched_conditions,
        'meta_info': meta_info,
    })

@require_GET
def search_suggest(request):
    """Instant rate-limited & validated JSON search API for predictive search autocomplete."""
    client_ip = get_client_ip(request)
    allowed, remaining, retry_after = check_rate_limit('api_search_suggest', client_ip, limit=60, window_seconds=60)
    if not allowed:
        log_security_event(request, 'API_RATE_LIMIT', severity='WARNING', details='search_suggest rate limit exceeded')
        resp = api_json_error('Too many search requests. Please slow down.', status=429, extra={'retry_after': retry_after})
        resp['Retry-After'] = str(retry_after)
        return resp

    raw_q = request.GET.get('q', '')
    if len(raw_q.strip()) > 100:
        return api_json_error('Query exceeds maximum allowed length (100 characters).', status=400)

    query = sanitize_search_query(raw_q, max_length=100)
    if not query or len(query) < 2:
        resp = JsonResponse({'medicines': [], 'categories': [], 'conditions': []})
        resp['Cache-Control'] = 'public, max-age=120, stale-while-revalidate=300'
        return resp

    ver = get_catalog_cache_version()
    cache_key = f'ss_v{ver}:{query.lower()}'
    payload = cache.get(cache_key)
    if payload is None:
        medicines_qs, categories_qs, conditions_qs, meta = execute_smart_search(query, for_autocomplete=True)

        meds_data = []
        for med in medicines_qs[:6]:
            meds_data.append({
                'name': med.name,
                'generic_name': med.generic_name,
                'form': med.form,
                'manufacturer': med.manufacturer.name if med.manufacturer else '',
                'image_url': med.get_display_image_url,
                'url': f'/medicines/{med.slug}/',
                'category': med.category.name if med.category else '',
            })

        cats_data = []
        for cat in categories_qs[:3]:
            cats_data.append({
                'name': cat.name,
                'url': f'/health-categories/{cat.slug}/',
                'item_count': cat.item_count,
            })

        conds_data = []
        for cond in conditions_qs[:3]:
            conds_data.append({
                'name': cond.name,
                'url': f'/health-categories/{cond.category.slug}/{cond.slug}/' if cond.category else f'/search/?q={quote(cond.name)}',
                'category_name': cond.category.name if cond.category else '',
            })

        payload = {
            'query': query,
            'medicines': meds_data,
            'categories': cats_data,
            'conditions': conds_data,
            'has_symptom_expansion': meta.get('has_symptom_expansion', False),
        }
        cache.set(cache_key, payload, 300)

    resp = JsonResponse(payload)
    resp['X-RateLimit-Remaining'] = str(remaining)
    resp['Cache-Control'] = 'public, max-age=120, stale-while-revalidate=300'
    return resp

def about(request):
    resp = render(request, 'about.html', {
        **build_static_seo('about'),
        'json_ld_list': [
            build_breadcrumb_json_ld([('Home', '/'), ('About Us', '/about/')]),
            build_local_business_json_ld(),
        ],
    })
    return _cache_public_response(request, resp, seconds=120)

def quality_standards(request):
    all_categories = get_categories_with_counts()
    resp = render(request, 'quality_standards.html', {
        'all_categories': all_categories,
        'nav_active': 'quality_standards',
        'json_ld_list': [
            build_breadcrumb_json_ld([('Home', '/'), ('Quality Standards', '/quality-standards/')]),
        ],
        **build_static_seo('quality_standards'),
    })
    return _cache_public_response(request, resp, seconds=120)

def _process_contact_inquiry(request, template_name, base_context, redirect_url):
    """Shared in-memory inquiry handler for both /contact/ and product detail pages."""
    client_ip = get_client_ip(request)
    contact_limit = 50 if settings.DEBUG else 5
    allowed, _, retry_after = check_rate_limit('contact_submit', client_ip, limit=contact_limit, window_seconds=900)
    if not allowed:
        log_security_event(request, 'CONTACT_RATE_LIMIT', severity='WARNING', details='Contact form rate limit exceeded')
        messages.error(request, f'Too many inquiry submissions. Please wait {max(1, retry_after // 60)} minute(s) or contact us via email/WhatsApp.')
        return render(request, template_name, {'contact_ts': generate_contact_form_token(), **base_context}, status=429)

    is_spam, _ = check_contact_spam_submission(request.POST)
    if is_spam:
        messages.error(request, 'Your inquiry could not be verified. Please wait a moment and resubmit without extra links.')
        return render(request, template_name, {'contact_ts': generate_contact_form_token(), **base_context}, status=400)

    errors, cleaned = validate_contact_payload(request.POST)
    if errors:
        for err in errors:
            messages.error(request, err)
        return render(request, template_name, {'form_data': cleaned, 'contact_ts': generate_contact_form_token(), **base_context}, status=400)

    delivery = dispatch_contact_inquiry_notifications(cleaned)
    email_sent = delivery['email_sent']
    whatsapp_sent = delivery['whatsapp_sent']

    if email_sent and whatsapp_sent:
        messages.success(
            request,
            'Thank you. Your wholesale inquiry has been sent to our export team via Email and WhatsApp. Our desk will respond shortly.'
        )
        return redirect(redirect_url)
    if email_sent:
        messages.success(
            request,
            'Thank you. Your wholesale inquiry has been sent to our export team via Email. Our desk will respond shortly.'
        )
        return redirect(redirect_url)
    if whatsapp_sent:
        messages.success(
            request,
            'Thank you. Your wholesale inquiry has been sent to our export team via WhatsApp. Our desk will respond shortly.'
        )
        return redirect(redirect_url)

    messages.error(
        request,
        'We are temporarily unable to dispatch automated inquiry alerts. Please contact our export desk directly at info@prcsurgical.com or +91 95293 97379.'
    )
    return render(request, template_name, {'form_data': cleaned, 'contact_ts': generate_contact_form_token(), **base_context}, status=503)


def _no_store_json(payload: dict, status: int = 200) -> JsonResponse:
    """Return a JSON response that is never cached publicly (safe for CSRF tokens)."""
    resp = JsonResponse(payload, status=status)
    resp['Cache-Control'] = 'private, no-store, no-cache, must-revalidate, max-age=0'
    resp['Pragma'] = 'no-cache'
    resp['Expires'] = '0'
    return resp


@require_http_methods(['GET', 'POST'])
def herbal_inquiry_api(request):
    """
    Same-origin CSRF-protected API for the VANMOOL Herbal SPA (/herbal/) contact
    and newsletter forms, reusing PRC SURGICAL's in-memory Email + Meta WhatsApp dispatchers.
    """
    if request.method == 'GET':
        return _no_store_json({
            'csrfToken': get_token(request),
            'contactTs': generate_contact_form_token(),
        })

    client_ip = get_client_ip(request)

    if len(request.body or b'') > 32768:
        return _no_store_json({'ok': False, 'error': 'Inquiry payload too large.'}, status=400)

    try:
        raw_data = json.loads((request.body or b'{}').decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _no_store_json({'ok': False, 'error': 'Invalid JSON payload.'}, status=400)

    if not isinstance(raw_data, dict):
        return _no_store_json({'ok': False, 'error': 'Invalid inquiry payload.'}, status=400)

    mode = str(raw_data.get('mode') or 'inquiry').strip().lower()
    rate_bucket = 'herbal_newsletter' if mode == 'newsletter' else 'herbal_inquiry'
    rate_limit_max = 100 if settings.DEBUG else 10
    allowed, _, retry_after = check_rate_limit(rate_bucket, client_ip, limit=rate_limit_max, window_seconds=900)
    if not allowed:
        log_security_event(request, 'CONTACT_RATE_LIMIT', severity='WARNING', details=f'Herbal API rate limit exceeded ({rate_bucket})')
        return _no_store_json({
            'ok': False,
            'error': f'Too many inquiry submissions. Please wait {max(1, retry_after // 60)} minute(s) or contact us via WhatsApp.',
        }, status=429)

    is_spam, _ = check_contact_spam_submission(raw_data)
    if is_spam:
        return _no_store_json({
            'ok': False,
            'error': 'Your inquiry could not be verified. Please wait a moment and resubmit without extra links.',
        }, status=400)

    if mode == 'newsletter':
        raw_email = str(raw_data.get('email') or '').strip()
        newsletter_payload = {
            'name': 'VANMOOL Newsletter Subscriber',
            'company': 'VANMOOL Herbal',
            'email': raw_email,
            'phone': '0000000000',
            'country': '',
            'product': '[VANMOOL Herbal] Newsletter Subscription',
            'message': f'New newsletter subscription from {raw_email} on VANMOOL Herbal (/herbal/).',
        }
        errors, cleaned = validate_contact_payload(newsletter_payload)
        if errors:
            return _no_store_json({'ok': False, 'error': errors[0]}, status=400)

        cleaned['phone'] = 'Not provided'
        email_res = send_inquiry_email(cleaned)
        if email_res['sent']:
            return _no_store_json({
                'ok': True,
                'delivered': True,
                'email_sent': True,
                'whatsapp_sent': False,
            }, status=200)
        if not email_res['configured']:
            return _no_store_json({
                'ok': True,
                'delivered': False,
                'email_sent': False,
                'whatsapp_sent': False,
            }, status=202)
        return _no_store_json({
            'ok': False,
            'delivered': False,
            'error': 'Unable to register subscription right now. Please contact info@prcsurgical.com.',
        }, status=503)

    phone_input = str(raw_data.get('phone') or '').strip()
    raw_product = str(raw_data.get('product') or '').strip() or 'General Herbal Inquiry'
    tagged_product = raw_product if raw_product.startswith('[VANMOOL Herbal]') else f'[VANMOOL Herbal] {raw_product}'
    inquiry_payload = {
        'name': raw_data.get('name', ''),
        'company': str(raw_data.get('company') or 'VANMOOL Herbal').strip(),
        'email': raw_data.get('email', ''),
        'phone': phone_input if phone_input else '0000000000',
        'country': raw_data.get('country', ''),
        'product': tagged_product,
        'message': raw_data.get('message', ''),
    }
    errors, cleaned = validate_contact_payload(inquiry_payload)
    if errors:
        return _no_store_json({'ok': False, 'error': errors[0]}, status=400)
    if not phone_input:
        cleaned['phone'] = 'Not provided'

    delivery = dispatch_contact_inquiry_notifications(cleaned)
    delivered = bool(delivery['email_sent'] or delivery['whatsapp_sent'])
    configured = bool(delivery['email_configured'] or delivery['whatsapp_configured'])

    if delivered:
        return _no_store_json({
            'ok': True,
            'delivered': True,
            'email_sent': delivery['email_sent'],
            'whatsapp_sent': delivery['whatsapp_sent'],
        }, status=200)
    if not configured:
        return _no_store_json({
            'ok': True,
            'delivered': False,
            'email_sent': False,
            'whatsapp_sent': False,
        }, status=202)
    return _no_store_json({
        'ok': False,
        'delivered': False,
        'error': 'We are temporarily unable to dispatch automated inquiry alerts. Please contact us via WhatsApp or info@prcsurgical.com.',
    }, status=503)


def contact(request):
    static_seo = {
        **build_static_seo('contact'),
        'json_ld_list': [
            build_breadcrumb_json_ld([('Home', '/'), ('Contact Us', '/contact/')]),
            build_local_business_json_ld(),
        ],
    }
    if request.method == 'POST':
        return _process_contact_inquiry(
            request,
            'contact.html',
            static_seo,
            'catalogue:contact',
        )
    return render(request, 'contact.html', {'contact_ts': generate_contact_form_token(), **static_seo})

def faq(request):
    resp = render(request, 'faq.html', {
        **build_static_seo('faq'),
        'json_ld_list': [
            build_breadcrumb_json_ld([('Home', '/'), ('FAQ', '/faq/')]),
            build_faq_json_ld(SITE_EXPORT_FAQS),
        ],
    })
    return _cache_public_response(request, resp, seconds=120)

def disclaimer(request):
    return _cache_public_response(request, render(request, 'disclaimer.html', build_static_seo('disclaimer')), seconds=120)

def privacy_policy(request):
    return _cache_public_response(request, render(request, 'privacy_policy.html', build_static_seo('privacy_policy')), seconds=120)

def terms_conditions(request):
    return _cache_public_response(request, render(request, 'terms_conditions.html', build_static_seo('terms_conditions')), seconds=120)


def region_detail(request, slug):
    """Render published international B2B region landing pages (unpublished drafts return 404)."""
    region = get_object_or_404(RegionLandingPage, slug=slug, is_published=True)
    categories = get_categories_with_counts()[:8]
    json_ld_list = [
        build_breadcrumb_json_ld([
            ('Home', '/'),
            (region.region_name, f'/export/{region.slug}/'),
        ]),
    ]
    resp = render(request, 'export/region_detail.html', {
        'region': region,
        'categories': categories,
        'seo_title': region.title if len(region.title) <= 60 else fit_title(region.region_name),
        'seo_description': fit_meta_description(region.meta_description),
        'seo_og_type': 'website',
        'json_ld_list': json_ld_list,
    })
    return _cache_public_response(request, resp, seconds=120)


@require_GET
def security_events_api(request):
    """
    Authenticated, RBAC-protected, rate-limited JSON Security Audit API (`superadmin` + verified 2FA).
    """
    if not request.user.is_authenticated or not request.user.is_active:
        return api_json_error('Authentication credentials were not provided.', status=401)

    if get_user_role(request.user) != 'superadmin':
        log_security_event(request, 'API_FORBIDDEN', severity='WARNING', user=request.user, details='Non-superadmin accessed security API')
        return api_json_error('SuperAdmin role required.', status=403)

    from .security_utils import get_or_create_security_profile
    profile = get_or_create_security_profile(request.user)
    if profile and profile.totp_enabled:
        if not (request.session.get('_2fa_verified') is True and request.session.get('_2fa_user_id') == request.user.pk):
            return api_json_error('Two-factor authentication verification required.', status=403)

    allowed, remaining, retry_after = check_rate_limit(
        'api_security_events', f"{request.user.pk}:{get_client_ip(request)}", limit=30, window_seconds=60
    )
    if not allowed:
        resp = api_json_error('Rate limit exceeded for security audit API.', status=429, extra={'retry_after': retry_after})
        resp['Retry-After'] = str(retry_after)
        return resp

    raw_limit = request.GET.get('limit', '25').strip()
    try:
        limit = int(raw_limit)
        if limit < 1 or limit > 100:
            raise ValueError()
    except ValueError:
        return api_json_error("Parameter 'limit' must be an integer between 1 and 100.", status=400)

    severity = request.GET.get('severity', '').strip().upper()
    if severity and severity not in ('INFO', 'WARNING', 'CRITICAL'):
        return api_json_error("Parameter 'severity' must be one of INFO, WARNING, CRITICAL.", status=400)

    from .models import SecurityAuditLog
    qs = SecurityAuditLog.objects.all()
    if severity:
        qs = qs.filter(severity=severity)

    events = [
        {
            'id': ev.id,
            'event_type': ev.event_type,
            'severity': ev.severity,
            'username': ev.username,
            'ip_address': ev.ip_address,
            'cf_ray': ev.cf_ray,
            'path': ev.path,
            'details': ev.details,
            'created_at': ev.created_at.isoformat(),
        }
        for ev in qs[:limit]
    ]
    resp = JsonResponse({'count': len(events), 'events': events})
    resp['X-RateLimit-Remaining'] = str(remaining)
    return resp


def csrf_failure_view(request, reason=''):
    """Log CSRF verification failures and return a clean 403 Forbidden response."""
    log_security_event(request, 'CSRF_FAILURE', severity='WARNING', details=f"CSRF check failed: {reason[:160]}")
    return HttpResponseForbidden(
        '<h1>403 Forbidden — Security Verification Failed</h1>'
        '<p>CSRF token missing or invalid. Please reload the page and resubmit the form.</p>'
    )


@require_GET
def robots_txt(request):
    """Serve dynamic robots.txt with SITE_BASE_URL sitemap pointers for PRC SURGICAL and VANMOOL Herbal."""
    base_url = get_site_base_url()
    lines = [
        'User-agent: *',
        'Allow: /',
        'Disallow: /admin/',
        'Disallow: /dashboard/',
        'Disallow: /search/',
        'Disallow: /api/',
        f'Sitemap: {base_url}/sitemap.xml',
        f'Sitemap: {base_url}/herbal/sitemap.xml',
    ]
    resp = HttpResponse('\n'.join(lines) + '\n', content_type='text/plain; charset=utf-8')
    resp['Cache-Control'] = 'public, s-maxage=3600, stale-while-revalidate=86400'
    return resp


@require_GET
def sitemap_xml(request):
    """Serve XML sitemap anchored to SITE_BASE_URL with Vercel CDN edge caching (no LocMemCache)."""
    from .sitemaps import (
        HealthCategorySitemap,
        HealthConditionSitemap,
        MedicineSitemap,
        RegionSitemap,
        StaticViewSitemap,
    )

    sitemaps = {
        'static': StaticViewSitemap,
        'categories': HealthCategorySitemap,
        'conditions': HealthConditionSitemap,
        'medicines': MedicineSitemap,
        'regions': RegionSitemap,
    }
    resp = django_sitemap(request, sitemaps=sitemaps)
    if hasattr(resp, 'render') and callable(resp.render):
        resp.render()
    resp['Content-Type'] = 'application/xml; charset=utf-8'
    resp['Cache-Control'] = 'public, s-maxage=3600, stale-while-revalidate=86400'
    return resp
