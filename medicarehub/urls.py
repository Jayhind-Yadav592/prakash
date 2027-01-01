"""
URL configuration for medicarehub project.
"""
import os
from pathlib import Path
from django.contrib import admin
from django.http import Http404
from django.urls import path, include, re_path
from django.conf import settings
from django.conf.urls.static import static
from django.views.generic.base import RedirectView
from django.views.static import serve
from catalogue import views as catalogue_views

LOCAL_HERBAL_DIST_DIR = Path(
    os.environ.get('HERBAL_DIST_DIR', r'C:\Users\admin\Documents\PRC_SURGICAL\herbal products\dist')
)


def serve_local_herbal_spa(request, path=''):
    """Local DEBUG-only helper serving the built VANMOOL Herbal SPA under /herbal/."""
    dist_root = LOCAL_HERBAL_DIST_DIR.resolve()
    if not dist_root.is_dir():
        raise Http404('Local Herbal build directory not found.')

    rel_path = (path or '').lstrip('/')
    if rel_path:
        try:
            candidate = (dist_root / rel_path).resolve()
            candidate.relative_to(dist_root)
        except ValueError as exc:
            raise Http404('Invalid path.') from exc

        if candidate.is_file():
            return serve(request, rel_path, document_root=str(dist_root))
        if rel_path.startswith('assets/'):
            raise Http404('Herbal asset not found.')

    response = serve(request, 'index.html', document_root=str(dist_root))
    response['Cache-Control'] = 'no-cache, must-revalidate'
    return response


urlpatterns = [
    path('admin/', admin.site.urls),
    path('dashboard/', include('catalogue.dashboard_urls')),
    path('robots.txt', catalogue_views.robots_txt, name='robots_txt'),
    path('sitemap.xml', catalogue_views.sitemap_xml, name='sitemap_xml'),
    path('favicon.ico', RedirectView.as_view(url='/static/favicon.ico', permanent=True)),
    path('', include('catalogue.urls')),
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
    re_path(r'^static/(?P<path>.*)$', serve, {'document_root': settings.STATIC_ROOT}),
]

if settings.DEBUG:
    urlpatterns = [
        path('herbal', RedirectView.as_view(url='/herbal/', permanent=False)),
        re_path(r'^herbal/(?P<path>.*)$', serve_local_herbal_spa),
    ] + urlpatterns
