from django.urls import path
from . import views

app_name = 'catalogue'

urlpatterns = [
    path('', views.home, name='home'),
    path('medicines/', views.medicine_list, name='medicine_list'),
    path('medicines/<slug:slug>/', views.medicine_detail, name='medicine_detail'),
    path('health-categories/', views.category_list, name='category_list'),
    path('health-categories/<slug:slug>/', views.category_detail, name='category_detail'),
    path('health-categories/<slug:category_slug>/<slug:condition_slug>/', views.condition_detail, name='condition_detail'),
    path('search/', views.search, name='search'),
    path('api/search-suggest/', views.search_suggest, name='search_suggest'),
    path('api/herbal-inquiry/', views.herbal_inquiry_api, name='herbal_inquiry_api'),
    path('api/v1/security/events/', views.security_events_api, name='security_events_api'),
    path('about/', views.about, name='about'),
    path('quality-standards/', views.quality_standards, name='quality_standards'),
    path('contact/', views.contact, name='contact'),
    path('faq/', views.faq, name='faq'),
    path('disclaimer/', views.disclaimer, name='disclaimer'),
    path('privacy-policy/', views.privacy_policy, name='privacy_policy'),
    path('terms-and-conditions/', views.terms_conditions, name='terms_conditions'),
    path('export/<slug:slug>/', views.region_detail, name='region_detail'),
    path('category/<slug:slug>/', views.category_detail_redirect, name='category_redirect'),
]
