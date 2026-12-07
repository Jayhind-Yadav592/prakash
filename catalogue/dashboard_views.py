import logging
import secrets
from functools import wraps

import cloudinary
import cloudinary.uploader
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login as auth_login, logout as auth_logout
from django.core import signing
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db import OperationalError, ProgrammingError
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify
from django.views.decorators.http import require_http_methods

from .models import CategoryImage, HealthCategory, Manufacturer, Medicine, MedicineImage, SecurityAuditLog, UserSecurityProfile
from .security_utils import (
    build_otpauth_uri,
    check_rate_limit,
    decrypt_secret,
    encrypt_secret,
    generate_backup_codes,
    generate_totp_secret,
    get_client_ip,
    get_or_create_security_profile,
    get_safe_redirect_url,
    get_user_role,
    handle_post_login_security_checks,
    is_login_locked,
    log_security_event,
    parse_positive_int,
    rbac_required,
    record_failed_login,
    render_qr_svg,
    reset_failed_login,
    sanitize_search_query,
    sanitize_text_input,
    user_has_role,
    validate_external_image_url,
    validate_image_upload,
    verify_and_consume_backup_code,
    verify_totp_code,
)

logger = logging.getLogger(__name__)
PRE_2FA_SALT = 'prc-surgical-pre-2fa-v1'


def save_uploaded_media(uploaded_file, folder='medicare/medicines'):
    """
    Validates image size/type/magic-bytes strictly and saves using an unpredictable UUID filename.
    Uploads to Cloudinary when configured; falls back to local default_storage cleanly.
    """
    is_valid, safe_name_or_err = validate_image_upload(uploaded_file)
    if not is_valid:
        raise ValueError(safe_name_or_err)

    uploaded_file.name = safe_name_or_err
    uploaded_file.seek(0)

    try:
        cfg = cloudinary.config()
        if cfg.cloud_name and cfg.api_key and cfg.api_secret:
            res = cloudinary.uploader.upload(
                uploaded_file,
                folder=folder,
                resource_type='image',
                allowed_formats=['png', 'jpg', 'jpeg', 'webp'],
                use_filename=False,
                unique_filename=True,
            )
            sec_url = res.get('secure_url')
            if sec_url:
                return sec_url
    except Exception as e:
        logger.warning(f"Cloudinary upload failed: {e}. Falling back to local storage.")

    uploaded_file.seek(0)
    from django.core.files.storage import default_storage
    subfolder = folder.split('/')[-1]
    return default_storage.save(f"{subfolder}/{safe_name_or_err}", uploaded_file)


def is_admin_user(user):
    return user.is_authenticated and user.is_active and (user.is_staff or user.is_superuser)


def clear_catalog_cache():
    """Clear cached catalog querysets so changes reflect immediately."""
    cache.delete('site_stats')
    cache.delete('categories_with_counts')
    cache.delete('active_manufacturers_annotated')
    cache.delete('active_forms')
    cache.delete('all_gallery_medicines')


def get_unique_slug(model_class, text, current_id=None):
    base_slug = slugify(text) or "item"
    slug = base_slug
    counter = 1
    qs = model_class.objects.filter(slug=slug)
    if current_id:
        qs = qs.exclude(id=current_id)
    while qs.exists():
        slug = f"{base_slug}-{counter}"
        counter += 1
        qs = model_class.objects.filter(slug=slug)
        if current_id:
            qs = qs.exclude(id=current_id)
    return slug


def _resolve_pending_2fa_user(request):
    """Resolve User awaiting 2FA verification either from signed pre-auth session or partial admin login."""
    if is_admin_user(request.user):
        profile = get_or_create_security_profile(request.user)
        if profile and profile.totp_enabled and request.session.get('_2fa_verified') is not True:
            return request.user, True
    token = request.session.get('_pre_2fa_token')
    if not token:
        return None, False
    try:
        data = signing.loads(token, salt=PRE_2FA_SALT, max_age=300)
        uid = data.get('uid')
        User = get_user_model()
        user = User.objects.filter(pk=uid, is_active=True).first()
        if user and (user.is_staff or user.is_superuser):
            return user, False
    except signing.BadSignature:
        request.session.pop('_pre_2fa_token', None)
    return None, False


def dashboard_login(request):
    """Hardened Admin Dashboard Login view with brute-force lockout, safe redirect, and 2FA challenge."""
    raw_next = request.POST.get('next') or request.GET.get('next', '')
    next_url = get_safe_redirect_url(request, raw_next, fallback='dashboard:home')

    if is_admin_user(request.user):
        profile = get_or_create_security_profile(request.user)
        if profile and profile.totp_enabled and request.session.get('_2fa_verified') is not True:
            return redirect('dashboard:two_factor_verify')
        return redirect(next_url)

    if request.method == 'POST':
        username = sanitize_text_input(request.POST.get('username', ''), max_length=150)
        password = request.POST.get('password', '')

        locked, wait_secs = is_login_locked(request, username)
        if locked:
            log_security_event(
                request, 'LOCKOUT_BLOCKED', severity='WARNING',
                username=username, details=f"Blocked login during lockout ({wait_secs}s remaining)"
            )
            messages.error(
                request,
                f"Account or IP temporarily locked due to too many failed attempts. Try again in {max(1, wait_secs // 60)} minute(s)."
            )
            return render(request, 'dashboard/login.html', {'next': next_url if next_url != 'dashboard:home' else '', 'username': username}, status=429)

        client_ip = get_client_ip(request)
        ip_ok, _, retry_after = check_rate_limit('dashboard_login_ip', client_ip, limit=15, window_seconds=900)
        if not ip_ok:
            log_security_event(request, 'LOGIN_RATE_LIMIT', severity='WARNING', username=username, details='IP login rate limit hit')
            messages.error(request, f"Too many login requests from your network. Retry in {max(1, retry_after // 60)} minute(s).")
            return render(request, 'dashboard/login.html', {'next': next_url if next_url != 'dashboard:home' else '', 'username': username}, status=429)

        if not username or not password:
            messages.error(request, 'Please provide both username and password.')
            return render(request, 'dashboard/login.html', {'next': next_url if next_url != 'dashboard:home' else '', 'username': username})

        user = authenticate(request, username=username, password=password)
        if user is not None and user.is_active and (user.is_staff or user.is_superuser):
            reset_failed_login(request, user)
            profile = get_or_create_security_profile(user)

            if profile and profile.totp_enabled:
                request.session['_pre_2fa_token'] = signing.dumps(
                    {'uid': user.pk, 'nonce': secrets.token_hex(8)},
                    salt=PRE_2FA_SALT,
                )
                request.session['_pre_2fa_next'] = next_url
                log_security_event(request, 'LOGIN_2FA_CHALLENGE', user=user, details='Password verified; awaiting TOTP challenge')
                return redirect('dashboard:two_factor_verify')

            auth_login(request, user)
            request.session.cycle_key()
            request.session['_2fa_verified'] = False
            anomaly = handle_post_login_security_checks(request, user)
            log_security_event(request, 'LOGIN_SUCCESS', user=user, details=f"Dashboard login succeeded (2FA=disabled, anomaly={anomaly})")

            if getattr(settings, 'REQUIRE_ADMIN_2FA', False):
                messages.warning(request, 'Two-Factor Authentication (2FA) is mandatory. Please enroll your authenticator app now.')
                return redirect('dashboard:security_settings')

            if anomaly:
                messages.warning(request, 'Security notice: New IP or device detected for this session. Review your Security Center if unexpected.')
            messages.success(request, f'Welcome back, {user.username}!')
            return redirect(next_url)

        record_failed_login(request, username, reason='Invalid dashboard credentials or insufficient permissions')
        messages.error(request, 'Invalid credentials or administrative privileges required.')

    return render(request, 'dashboard/login.html', {'next': next_url if next_url != 'dashboard:home' else ''})


def dashboard_two_factor_verify(request):
    """TOTP / Recovery Backup Code verification step protecting /dashboard/ and /admin/."""
    user, already_partial_auth = _resolve_pending_2fa_user(request)
    if not user:
        messages.info(request, 'Please sign in first to verify two-factor authentication.')
        return redirect('dashboard:login')

    profile = get_or_create_security_profile(user)
    if not profile or not profile.totp_enabled or not profile.totp_secret_encrypted:
        return redirect('dashboard:login')

    raw_next = request.POST.get('next') or request.GET.get('next') or request.session.get('_pre_2fa_next', '')
    next_url = get_safe_redirect_url(request, raw_next, fallback='dashboard:home')

    if request.method == 'POST':
        client_ip = get_client_ip(request)
        otp_ok, _, retry_after = check_rate_limit('2fa_verify', f"{user.pk}:{client_ip}", limit=5, window_seconds=600)
        if not otp_ok:
            log_security_event(
                request, '2FA_BRUTE_FORCE', severity='CRITICAL', user=user,
                details='Exceeded 2FA verification attempts; session invalidated'
            )
            request.session.pop('_pre_2fa_token', None)
            if already_partial_auth:
                auth_logout(request)
            messages.error(request, f'Too many invalid 2FA attempts. Signed out for safety; retry after {max(1, retry_after // 60)} minute(s).')
            return render(request, 'dashboard/two_factor_verify.html', {'username': user.username, 'next': next_url}, status=429)

        submitted_code = sanitize_text_input(request.POST.get('otp_code', ''), max_length=32)
        try:
            secret = decrypt_secret(profile.totp_secret_encrypted)
        except Exception:
            log_security_event(request, '2FA_SECRET_ERROR', severity='CRITICAL', user=user, details='Failed to decrypt TOTP seed')
            messages.error(request, '2FA configuration error. Contact SuperAdmin.')
            return redirect('dashboard:login')

        totp_valid, matched_step = verify_totp_code(secret, submitted_code, last_used_step=profile.last_totp_step)
        used_backup = False
        if totp_valid:
            profile.last_totp_step = matched_step
            profile.save(update_fields=['last_totp_step', 'updated_at'])
        else:
            used_backup = verify_and_consume_backup_code(profile, submitted_code)

        if totp_valid or used_backup:
            if not already_partial_auth:
                auth_login(request, user)
            request.session.cycle_key()
            request.session.pop('_pre_2fa_token', None)
            request.session.pop('_pre_2fa_next', None)
            request.session['_2fa_verified'] = True
            request.session['_2fa_user_id'] = user.pk
            reset_failed_login(request, user)
            anomaly = handle_post_login_security_checks(request, user)
            event_name = 'BACKUP_CODE_USED' if used_backup else '2FA_VERIFY_SUCCESS'
            log_security_event(
                request, event_name,
                severity='WARNING' if used_backup else 'INFO',
                user=user,
                details=f"2FA completed (used_backup={used_backup}, anomaly={anomaly})"
            )
            if used_backup:
                messages.warning(request, 'Signed in using a single-use recovery backup code. Consider regenerating backup codes in Security Center.')
            elif anomaly:
                messages.warning(request, 'Security notice: New IP or device detected for this session.')
            messages.success(request, f'2FA verified. Welcome, {user.username}!')
            return redirect(next_url)

        log_security_event(
            request, '2FA_FAILED', severity='CRITICAL', user=user,
            details='Invalid 2FA TOTP / recovery code entered after password authentication'
        )
        messages.error(request, 'Invalid 6-digit authenticator code or recovery code.')

    return render(request, 'dashboard/two_factor_verify.html', {
        'username': user.username,
        'next': next_url if next_url != 'dashboard:home' else '',
    })


def dashboard_logout(request):
    """CSRF-protected POST Logout view."""
    if request.method != 'POST':
        if is_admin_user(request.user):
            return redirect('dashboard:home')
        return redirect('dashboard:login')
    if request.user.is_authenticated:
        log_security_event(request, 'LOGOUT', user=request.user, details='Dashboard session signed out')
    auth_logout(request)
    messages.info(request, 'You have been logged out securely.')
    return redirect('dashboard:login')


@rbac_required('viewer')
def dashboard_home(request):
    """Main dashboard overview with KPI cards and recent medicines."""
    total_medicines = Medicine.objects.count()
    active_medicines = Medicine.objects.filter(is_active=True).count()
    total_categories = HealthCategory.objects.count()
    total_manufacturers = Manufacturer.objects.count()
    rx_count = Medicine.objects.filter(prescription_required=True).count()
    otc_count = total_medicines - rx_count

    recent_medicines = (
        Medicine.objects.select_related('manufacturer', 'category')
        .prefetch_related('images', 'category_image_assets')
        .order_by('-updated_at')[:8]
    )

    top_categories = (
        HealthCategory.objects.annotate(
            med_count=Count('primary_medicines', filter=Q(primary_medicines__is_active=True))
        )
        .order_by('-med_count')[:6]
    )

    profile = get_or_create_security_profile(request.user)
    context = {
        'total_medicines': total_medicines,
        'active_medicines': active_medicines,
        'total_categories': total_categories,
        'total_manufacturers': total_manufacturers,
        'rx_count': rx_count,
        'otc_count': otc_count,
        'recent_medicines': recent_medicines,
        'top_categories': top_categories,
        'nav_active': 'home',
        'user_role': get_user_role(request.user),
        'totp_enabled': bool(profile and profile.totp_enabled),
    }
    return render(request, 'dashboard/home.html', context)


@rbac_required('viewer')
def dashboard_medicine_list(request):
    """List of all medicines with live search, category filter, and pagination."""
    query = sanitize_search_query(request.GET.get('q', ''), max_length=100)
    raw_cat = request.GET.get('category', '').strip()
    category_int = parse_positive_int(raw_cat)
    status_filter = request.GET.get('status', '').strip()
    if status_filter not in ('', 'active', 'inactive'):
        status_filter = ''

    medicines = Medicine.objects.select_related('manufacturer', 'category').prefetch_related('images', 'category_image_assets').order_by('-updated_at')

    if query:
        medicines = medicines.filter(
            Q(name__icontains=query) |
            Q(generic_name__icontains=query) |
            Q(composition__icontains=query) |
            Q(brand_name__icontains=query) |
            Q(manufacturer__name__icontains=query)
        )

    if category_int:
        medicines = medicines.filter(
            Q(category_id=category_int) | Q(categories__id=category_int)
        ).distinct()

    if status_filter == 'active':
        medicines = medicines.filter(is_active=True)
    elif status_filter == 'inactive':
        medicines = medicines.filter(is_active=False)

    paginator = Paginator(medicines, 20)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    categories = HealthCategory.objects.order_by('name')

    context = {
        'page_obj': page_obj,
        'categories': categories,
        'query': query,
        'selected_category': str(category_int) if category_int else '',
        'selected_status': status_filter,
        'total_found': paginator.count,
        'nav_active': 'medicines',
        'user_role': get_user_role(request.user),
    }
    return render(request, 'dashboard/medicine_list.html', context)


@rbac_required('catalog_editor')
def dashboard_medicine_add(request):
    """Add a new medicine with strictly validated image upload and category assignment."""
    categories = HealthCategory.objects.order_by('name')
    manufacturers = Manufacturer.objects.order_by('name')
    common_forms = ['Tablet', 'Capsule', 'Syrup', 'Injection', 'Cream', 'Ointment', 'Gel', 'Drops', 'Inhaler', 'Suspension', 'Powder']

    if request.method == 'POST':
        name = sanitize_text_input(request.POST.get('name', ''), max_length=255)
        if not name:
            messages.error(request, 'Medicine Name is required.')
            return render(request, 'dashboard/medicine_form.html', {
                'medicine': None,
                'categories': categories,
                'manufacturers': manufacturers,
                'common_forms': common_forms,
                'nav_active': 'medicines_add',
                'action': 'add'
            })

        image_url = request.POST.get('image_url', '').strip()
        if image_url:
            url_ok, url_res = validate_external_image_url(image_url)
            if not url_ok:
                log_security_event(request, 'UPLOAD_URL_REJECTED', severity='WARNING', user=request.user, details=url_res)
                messages.error(request, url_res)
                return render(request, 'dashboard/medicine_form.html', {
                    'medicine': None,
                    'categories': categories,
                    'manufacturers': manufacturers,
                    'common_forms': common_forms,
                    'nav_active': 'medicines_add',
                    'action': 'add'
                }, status=400)
            image_url = url_res

        if 'image' in request.FILES:
            img_ok, img_res = validate_image_upload(request.FILES['image'])
            if not img_ok:
                log_security_event(request, 'UPLOAD_REJECTED', severity='WARNING', user=request.user, details=img_res)
                messages.error(request, img_res)
                return render(request, 'dashboard/medicine_form.html', {
                    'medicine': None,
                    'categories': categories,
                    'manufacturers': manufacturers,
                    'common_forms': common_forms,
                    'nav_active': 'medicines_add',
                    'action': 'add'
                }, status=400)

        generic_name = sanitize_text_input(request.POST.get('generic_name', ''), 255)
        form = sanitize_text_input(request.POST.get('form', ''), 100)
        strength = sanitize_text_input(request.POST.get('strength', ''), 100)
        pack_size = sanitize_text_input(request.POST.get('pack_size', ''), 100)
        composition = sanitize_text_input(request.POST.get('composition', ''), 2000)
        description = sanitize_text_input(request.POST.get('description', ''), 3000)
        overview = sanitize_text_input(request.POST.get('overview', ''), 5000)
        uses = sanitize_text_input(request.POST.get('uses', ''), 5000)
        how_it_works = sanitize_text_input(request.POST.get('how_it_works', ''), 5000)
        side_effects = sanitize_text_input(request.POST.get('side_effects', ''), 5000)
        precautions = sanitize_text_input(request.POST.get('precautions', ''), 5000)
        storage = sanitize_text_input(request.POST.get('storage', ''), 2000)
        brand_name = sanitize_text_input(request.POST.get('brand_name', ''), 255)
        route = sanitize_text_input(request.POST.get('route', 'Oral'), 100)

        prescription_required = request.POST.get('prescription_required') == 'on'
        is_featured = request.POST.get('is_featured') == 'on'
        is_active = request.POST.get('is_active') == 'on'

        mfg_id = parse_positive_int(request.POST.get('manufacturer_id'))
        new_mfg_name = sanitize_text_input(request.POST.get('new_manufacturer', ''), 255)
        manufacturer = None
        if new_mfg_name:
            manufacturer, _ = Manufacturer.objects.get_or_create(
                name=new_mfg_name,
                defaults={'slug': get_unique_slug(Manufacturer, new_mfg_name)}
            )
        elif mfg_id:
            manufacturer = Manufacturer.objects.filter(id=mfg_id).first()

        if not manufacturer:
            manufacturer = Manufacturer.objects.first()
            if not manufacturer:
                manufacturer = Manufacturer.objects.create(name='General Pharma', slug='general-pharma')

        cat_id = parse_positive_int(request.POST.get('category_id'))
        category = HealthCategory.objects.filter(id=cat_id).first() if cat_id else None
        slug = get_unique_slug(Medicine, name)

        med = Medicine.objects.create(
            name=name,
            slug=slug,
            generic_name=generic_name,
            form=form,
            strength=strength,
            pack_size=pack_size,
            composition=composition,
            description=description,
            overview=overview,
            uses=uses,
            how_it_works=how_it_works,
            side_effects=side_effects,
            precautions=precautions,
            storage=storage,
            brand_name=brand_name,
            route=route,
            manufacturer=manufacturer,
            category=category,
            prescription_required=prescription_required,
            is_featured=is_featured,
            is_active=is_active,
        )

        if category:
            med.categories.set([category])

        if 'image' in request.FILES:
            uploaded_file = request.FILES['image']
            try:
                saved_asset = save_uploaded_media(uploaded_file, folder='medicare/medicines')
                MedicineImage.objects.create(medicine=med, image=saved_asset, is_primary=True)
            except ValueError as e:
                messages.warning(request, f"Medicine created, but image upload was rejected: {e}")
            except (OSError, PermissionError) as e:
                logger.error(f"Image file save failed: {e}")
                messages.warning(
                    request,
                    "Medicine was created, but image file could not be saved to disk because the server filesystem is read-only. "
                    "Please configure Cloudinary or provide a direct HTTPS Image URL."
                )
            except Exception as e:
                logger.error(f"Image upload error: {e}")
                messages.warning(request, f"Medicine created, but image upload encountered an error.")
        elif image_url:
            MedicineImage.objects.create(medicine=med, image=image_url, is_primary=True)

        clear_catalog_cache()
        log_security_event(request, 'MEDICINE_CREATED', user=request.user, details=f"Created medicine id={med.id} name='{med.name[:80]}'")
        messages.success(request, f"Medicine '{med.name}' was created successfully!")
        return redirect('dashboard:medicine_list')

    return render(request, 'dashboard/medicine_form.html', {
        'medicine': None,
        'categories': categories,
        'manufacturers': manufacturers,
        'common_forms': common_forms,
        'nav_active': 'medicines_add',
        'action': 'add'
    })


@rbac_required('catalog_editor')
def dashboard_medicine_edit(request, pk):
    """Edit existing medicine details and validate image replacement."""
    med = get_object_or_404(Medicine, pk=pk)
    categories = HealthCategory.objects.order_by('name')
    manufacturers = Manufacturer.objects.order_by('name')
    common_forms = ['Tablet', 'Capsule', 'Syrup', 'Injection', 'Cream', 'Ointment', 'Gel', 'Drops', 'Inhaler', 'Suspension', 'Powder']

    if request.method == 'POST':
        name = sanitize_text_input(request.POST.get('name', ''), 255)
        if not name:
            messages.error(request, 'Medicine Name cannot be empty.')
            return render(request, 'dashboard/medicine_form.html', {
                'medicine': med,
                'categories': categories,
                'manufacturers': manufacturers,
                'common_forms': common_forms,
                'nav_active': 'medicines',
                'action': 'edit'
            })

        image_url = request.POST.get('image_url', '').strip()
        if image_url:
            url_ok, url_res = validate_external_image_url(image_url)
            if not url_ok:
                log_security_event(request, 'UPLOAD_URL_REJECTED', severity='WARNING', user=request.user, details=url_res)
                messages.error(request, url_res)
                return render(request, 'dashboard/medicine_form.html', {
                    'medicine': med,
                    'categories': categories,
                    'manufacturers': manufacturers,
                    'common_forms': common_forms,
                    'nav_active': 'medicines',
                    'action': 'edit'
                }, status=400)
            image_url = url_res

        if 'image' in request.FILES:
            img_ok, img_res = validate_image_upload(request.FILES['image'])
            if not img_ok:
                log_security_event(request, 'UPLOAD_REJECTED', severity='WARNING', user=request.user, details=img_res)
                messages.error(request, img_res)
                return render(request, 'dashboard/medicine_form.html', {
                    'medicine': med,
                    'categories': categories,
                    'manufacturers': manufacturers,
                    'common_forms': common_forms,
                    'nav_active': 'medicines',
                    'action': 'edit'
                }, status=400)

        med.name = name
        med.generic_name = sanitize_text_input(request.POST.get('generic_name', ''), 255)
        med.form = sanitize_text_input(request.POST.get('form', ''), 100)
        med.strength = sanitize_text_input(request.POST.get('strength', ''), 100)
        med.pack_size = sanitize_text_input(request.POST.get('pack_size', ''), 100)
        med.composition = sanitize_text_input(request.POST.get('composition', ''), 2000)
        med.description = sanitize_text_input(request.POST.get('description', ''), 3000)
        med.overview = sanitize_text_input(request.POST.get('overview', ''), 5000)
        med.uses = sanitize_text_input(request.POST.get('uses', ''), 5000)
        med.how_it_works = sanitize_text_input(request.POST.get('how_it_works', ''), 5000)
        med.side_effects = sanitize_text_input(request.POST.get('side_effects', ''), 5000)
        med.precautions = sanitize_text_input(request.POST.get('precautions', ''), 5000)
        med.storage = sanitize_text_input(request.POST.get('storage', ''), 2000)
        med.brand_name = sanitize_text_input(request.POST.get('brand_name', ''), 255)
        med.route = sanitize_text_input(request.POST.get('route', 'Oral'), 100)

        med.prescription_required = request.POST.get('prescription_required') == 'on'
        med.is_featured = request.POST.get('is_featured') == 'on'
        med.is_active = request.POST.get('is_active') == 'on'

        mfg_id = parse_positive_int(request.POST.get('manufacturer_id'))
        new_mfg_name = sanitize_text_input(request.POST.get('new_manufacturer', ''), 255)
        if new_mfg_name:
            manufacturer, _ = Manufacturer.objects.get_or_create(
                name=new_mfg_name,
                defaults={'slug': get_unique_slug(Manufacturer, new_mfg_name)}
            )
            med.manufacturer = manufacturer
        elif mfg_id:
            mfg = Manufacturer.objects.filter(id=mfg_id).first()
            if mfg:
                med.manufacturer = mfg

        cat_id = parse_positive_int(request.POST.get('category_id'))
        if cat_id:
            category = HealthCategory.objects.filter(id=cat_id).first()
            med.category = category
            if category:
                med.categories.set([category])
        else:
            med.category = None

        if 'image' in request.FILES:
            uploaded_file = request.FILES['image']
            try:
                saved_asset = save_uploaded_media(uploaded_file, folder='medicare/medicines')
                primary_img = med.images.filter(is_primary=True).first() or med.images.first()
                if primary_img:
                    primary_img.image = saved_asset
                    primary_img.is_primary = True
                    primary_img.save()
                else:
                    MedicineImage.objects.create(medicine=med, image=saved_asset, is_primary=True)
            except ValueError as e:
                messages.warning(request, f"Medicine updated, but image upload rejected: {e}")
            except (OSError, PermissionError) as e:
                logger.error(f"Image file save failed: {e}")
                messages.warning(
                    request,
                    "Medicine details were updated, but image file could not be saved to disk because the server filesystem is read-only. "
                    "Please configure Cloudinary or provide a direct HTTPS Image URL."
                )
            except Exception as e:
                logger.error(f"Image upload error: {e}")
                messages.warning(request, "Medicine updated, but image upload encountered an error.")
        elif image_url:
            primary_img = med.images.filter(is_primary=True).first() or med.images.first()
            if primary_img:
                primary_img.image = image_url
                primary_img.is_primary = True
                primary_img.save()
            else:
                MedicineImage.objects.create(medicine=med, image=image_url, is_primary=True)

        med.save()
        clear_catalog_cache()
        log_security_event(request, 'MEDICINE_UPDATED', user=request.user, details=f"Updated medicine id={med.id} name='{med.name[:80]}'")
        messages.success(request, f"Medicine '{med.name}' was updated successfully!")
        return redirect('dashboard:medicine_list')

    return render(request, 'dashboard/medicine_form.html', {
        'medicine': med,
        'categories': categories,
        'manufacturers': manufacturers,
        'common_forms': common_forms,
        'nav_active': 'medicines',
        'action': 'edit'
    })


@rbac_required('superadmin')
def dashboard_medicine_delete(request, pk):
    """Delete a medicine with confirmation (SuperAdmin RBAC required)."""
    med = get_object_or_404(Medicine, pk=pk)
    if request.method == 'POST':
        med_name = med.name
        med_id = med.id
        med.delete()
        clear_catalog_cache()
        log_security_event(request, 'MEDICINE_DELETED', severity='WARNING', user=request.user, details=f"Deleted medicine id={med_id} name='{med_name[:80]}'")
        messages.success(request, f"Medicine '{med_name}' has been permanently deleted.")
        return redirect('dashboard:medicine_list')

    return render(request, 'dashboard/medicine_confirm_delete.html', {
        'medicine': med,
        'nav_active': 'medicines',
    })


@rbac_required('viewer')
def dashboard_category_list(request):
    """List of all health categories with medicine counts and edit options."""
    categories = HealthCategory.objects.annotate(
        medicine_count=Count('primary_medicines')
    ).order_by('name')

    context = {
        'categories': categories,
        'nav_active': 'categories',
        'user_role': get_user_role(request.user),
    }
    return render(request, 'dashboard/category_list.html', context)


@rbac_required('catalog_editor')
def dashboard_category_add(request):
    """Add a new health category with strict image validation."""
    if request.method == 'POST':
        name = sanitize_text_input(request.POST.get('name', ''), 255)
        if not name:
            messages.error(request, 'Category Name is required.')
            return render(request, 'dashboard/category_form.html', {'category': None, 'action': 'add', 'nav_active': 'categories'})

        if 'icon' in request.FILES:
            img_ok, img_res = validate_image_upload(request.FILES['icon'])
            if not img_ok:
                log_security_event(request, 'UPLOAD_REJECTED', severity='WARNING', user=request.user, details=img_res)
                messages.error(request, img_res)
                return render(request, 'dashboard/category_form.html', {'category': None, 'action': 'add', 'nav_active': 'categories'}, status=400)

        description = sanitize_text_input(request.POST.get('description', ''), 3000)
        slug = get_unique_slug(HealthCategory, name)

        cat = HealthCategory(name=name, slug=slug, description=description)
        if 'icon' in request.FILES:
            try:
                saved_icon = save_uploaded_media(request.FILES['icon'], folder='medicare/categories')
                cat.icon = saved_icon
                cat.save()
            except ValueError as e:
                messages.warning(request, f"Category created without image: {e}")
                cat.save()
            except (OSError, PermissionError) as e:
                logger.error(f"Category icon save failed: {e}")
                cat.save()
                messages.warning(
                    request,
                    "Category was created, but icon file could not be saved because the server filesystem is read-only. "
                    "Please configure Cloudinary in environment variables."
                )
            except Exception as e:
                cat.save()
                messages.warning(request, "Category created, but icon upload encountered an error.")
        else:
            cat.save()

        clear_catalog_cache()
        log_security_event(request, 'CATEGORY_CREATED', user=request.user, details=f"Created category id={cat.id} name='{cat.name[:80]}'")
        messages.success(request, f"Category '{cat.name}' created successfully!")
        return redirect('dashboard:category_list')

    return render(request, 'dashboard/category_form.html', {'category': None, 'action': 'add', 'nav_active': 'categories'})


@rbac_required('catalog_editor')
def dashboard_category_edit(request, pk):
    """Edit category name, description, and upload/change validated category image."""
    cat = get_object_or_404(HealthCategory, pk=pk)

    if request.method == 'POST':
        name = sanitize_text_input(request.POST.get('name', ''), 255)
        if not name:
            messages.error(request, 'Category Name cannot be empty.')
            return render(request, 'dashboard/category_form.html', {'category': cat, 'action': 'edit', 'nav_active': 'categories'})

        if 'icon' in request.FILES:
            img_ok, img_res = validate_image_upload(request.FILES['icon'])
            if not img_ok:
                log_security_event(request, 'UPLOAD_REJECTED', severity='WARNING', user=request.user, details=img_res)
                messages.error(request, img_res)
                return render(request, 'dashboard/category_form.html', {'category': cat, 'action': 'edit', 'nav_active': 'categories'}, status=400)

        cat.name = name
        cat.description = sanitize_text_input(request.POST.get('description', ''), 3000)

        if 'icon' in request.FILES:
            try:
                saved_icon = save_uploaded_media(request.FILES['icon'], folder='medicare/categories')
                cat.icon = saved_icon
                cat.save()
            except ValueError as e:
                cat.save(update_fields=['name', 'description'])
                messages.warning(request, f"Category updated, image upload rejected: {e}")
            except (OSError, PermissionError) as e:
                logger.error(f"Category icon save failed: {e}")
                cat.save(update_fields=['name', 'description'])
                messages.warning(
                    request,
                    "Category details were updated, but icon file could not be saved because the server filesystem is read-only. "
                    "Please configure Cloudinary in environment variables."
                )
            except Exception:
                cat.save(update_fields=['name', 'description'])
                messages.warning(request, "Category updated, but icon upload encountered an error.")
        else:
            cat.save()

        clear_catalog_cache()
        log_security_event(request, 'CATEGORY_UPDATED', user=request.user, details=f"Updated category id={cat.id} name='{cat.name[:80]}'")
        messages.success(request, f"Category '{cat.name}' updated successfully!")
        return redirect('dashboard:category_list')

    return render(request, 'dashboard/category_form.html', {'category': cat, 'action': 'edit', 'nav_active': 'categories'})


@rbac_required('superadmin')
def dashboard_category_delete(request, pk):
    """Delete a health category safely (SuperAdmin RBAC required)."""
    cat = get_object_or_404(HealthCategory, pk=pk)
    med_count = cat.primary_medicines.count()

    if request.method == 'POST':
        cat_name = cat.name
        cat_id = cat.id
        cat.primary_medicines.update(category=None)
        cat.delete()
        clear_catalog_cache()
        log_security_event(request, 'CATEGORY_DELETED', severity='WARNING', user=request.user, details=f"Deleted category id={cat_id} name='{cat_name[:80]}'")
        messages.success(request, f"Category '{cat_name}' has been deleted. (Medicines unlinked safely).")
        return redirect('dashboard:category_list')

    return render(request, 'dashboard/category_confirm_delete.html', {
        'category': cat,
        'med_count': med_count,
        'nav_active': 'categories',
    })


@rbac_required('viewer')
@require_http_methods(['GET', 'POST'])
def dashboard_security_settings(request):
    """
    2FA Enrollment/Management for staff accounts, plus SuperAdmin RBAC Role Management & Audit Log Viewer.
    """
    profile = get_or_create_security_profile(request.user)
    is_superadmin = user_has_role(request.user, 'superadmin')
    new_backup_codes = None

    if request.method == 'POST' and profile:
        action = request.POST.get('action', '').strip()

        if action == 'start_2fa':
            pending_secret = generate_totp_secret()
            request.session['_pending_2fa_setup_secret'] = pending_secret
            messages.info(request, 'Scan the QR code with your authenticator app and enter the 6-digit code below to activate 2FA.')

        elif action == 'confirm_2fa':
            current_pw = request.POST.get('current_password', '')
            otp_code = request.POST.get('otp_code', '')
            pending_secret = request.session.get('_pending_2fa_setup_secret', '')
            if not pending_secret:
                messages.error(request, '2FA setup session expired. Click Start 2FA Setup again.')
            elif not request.user.check_password(current_pw):
                log_security_event(request, '2FA_SETUP_BAD_PW', severity='WARNING', user=request.user, details='Incorrect password during 2FA confirmation')
                messages.error(request, 'Current password is incorrect.')
            else:
                ok, matched_step = verify_totp_code(pending_secret, otp_code)
                if not ok:
                    messages.error(request, 'Invalid 6-digit verification code. Check device clock synchronization and try again.')
                else:
                    codes, hashes = generate_backup_codes(count=8)
                    profile.totp_secret_encrypted = encrypt_secret(pending_secret)
                    profile.totp_enabled = True
                    profile.last_totp_step = matched_step
                    profile.backup_codes_hashes = hashes
                    profile.save(update_fields=['totp_secret_encrypted', 'totp_enabled', 'last_totp_step', 'backup_codes_hashes', 'updated_at'])
                    request.session.pop('_pending_2fa_setup_secret', None)
                    request.session['_2fa_verified'] = True
                    request.session['_2fa_user_id'] = request.user.pk
                    new_backup_codes = codes
                    log_security_event(request, '2FA_ENABLED', user=request.user, details='TOTP 2FA enabled with 8 recovery codes')
                    messages.success(request, 'Two-Factor Authentication (2FA) is now ENABLED! Save your recovery backup codes below immediately.')

        elif action == 'disable_2fa':
            current_pw = request.POST.get('current_password', '')
            otp_code = request.POST.get('otp_code', '')
            if not request.user.check_password(current_pw):
                messages.error(request, 'Current password is incorrect.')
            elif profile.totp_enabled and profile.totp_secret_encrypted:
                secret = decrypt_secret(profile.totp_secret_encrypted)
                ok, matched_step = verify_totp_code(secret, otp_code, last_used_step=profile.last_totp_step)
                if not ok and not verify_and_consume_backup_code(profile, otp_code):
                    messages.error(request, 'Valid 2FA or recovery code is required to disable 2FA.')
                else:
                    profile.totp_enabled = False
                    profile.totp_secret_encrypted = ''
                    profile.backup_codes_hashes = []
                    profile.last_totp_step = matched_step
                    profile.save()
                    request.session['_2fa_verified'] = False
                    log_security_event(request, '2FA_DISABLED', severity='WARNING', user=request.user, details='TOTP 2FA disabled by user')
                    messages.warning(request, 'Two-Factor Authentication has been disabled on your account.')

        elif action == 'regenerate_backup_codes':
            current_pw = request.POST.get('current_password', '')
            otp_code = request.POST.get('otp_code', '')
            if not profile.totp_enabled or not profile.totp_secret_encrypted:
                messages.error(request, 'Enable 2FA before regenerating backup codes.')
            elif not request.user.check_password(current_pw):
                messages.error(request, 'Current password is incorrect.')
            else:
                secret = decrypt_secret(profile.totp_secret_encrypted)
                ok, matched_step = verify_totp_code(secret, otp_code, last_used_step=profile.last_totp_step)
                if not ok:
                    messages.error(request, 'Valid current 6-digit authenticator code required.')
                else:
                    codes, hashes = generate_backup_codes(count=8)
                    profile.backup_codes_hashes = hashes
                    profile.last_totp_step = matched_step
                    profile.save(update_fields=['backup_codes_hashes', 'last_totp_step', 'updated_at'])
                    new_backup_codes = codes
                    log_security_event(request, 'BACKUP_CODES_REGENERATED', user=request.user, details='Regenerated 8 single-use 2FA recovery codes')
                    messages.success(request, 'New single-use recovery codes generated. Previous codes are now invalid.')

        elif action == 'update_role' and is_superadmin:
            target_uid = parse_positive_int(request.POST.get('target_user_id'))
            new_role = request.POST.get('role', '').strip()
            if target_uid and new_role in ('viewer', 'catalog_editor', 'superadmin'):
                User = get_user_model()
                target_user = User.objects.filter(pk=target_uid).first()
                if target_user:
                    if target_user.pk == request.user.pk and new_role != 'superadmin':
                        messages.error(request, 'You cannot demote your own active SuperAdmin role.')
                    else:
                        t_profile = get_or_create_security_profile(target_user)
                        if t_profile:
                            old_role = t_profile.role
                            t_profile.role = new_role
                            t_profile.save(update_fields=['role', 'updated_at'])
                            log_security_event(
                                request, 'RBAC_ROLE_CHANGED', severity='WARNING', user=request.user,
                                details=f"Changed {target_user.username} role from {old_role} to {new_role}"
                            )
                            messages.success(request, f"Updated role for '{target_user.username}' to '{new_role}'.")

        elif action == 'unlock_user' and is_superadmin:
            target_uid = parse_positive_int(request.POST.get('target_user_id'))
            if target_uid:
                User = get_user_model()
                target_user = User.objects.filter(pk=target_uid).first()
                if target_user:
                    t_profile = get_or_create_security_profile(target_user)
                    if t_profile:
                        t_profile.failed_login_count = 0
                        t_profile.locked_until = None
                        t_profile.save(update_fields=['failed_login_count', 'locked_until', 'updated_at'])
                        log_security_event(request, 'ACCOUNT_UNLOCKED', user=request.user, details=f"Unlocked '{target_user.username}'")
                        messages.success(request, f"Account '{target_user.username}' unlocked.")

    pending_secret = request.session.get('_pending_2fa_setup_secret', '')
    qr_svg = ''
    if pending_secret:
        uri = build_otpauth_uri(request.user.username, pending_secret)
        qr_svg = render_qr_svg(uri)

    audit_logs = []
    staff_users = []
    if is_superadmin:
        try:
            audit_logs = list(SecurityAuditLog.objects.all()[:40])
            User = get_user_model()
            staff_users = list(User.objects.filter(Q(is_staff=True) | Q(is_superuser=True)).select_related('security_profile').order_by('username'))
        except (OperationalError, ProgrammingError):
            pass

    return render(request, 'dashboard/security_settings.html', {
        'profile': profile,
        'user_role': get_user_role(request.user),
        'is_superadmin': is_superadmin,
        'pending_secret': pending_secret,
        'qr_svg': qr_svg,
        'new_backup_codes': new_backup_codes,
        'remaining_backup_count': len(profile.backup_codes_hashes) if (profile and profile.backup_codes_hashes) else 0,
        'audit_logs': audit_logs,
        'staff_users': staff_users,
        'nav_active': 'security',
    })
