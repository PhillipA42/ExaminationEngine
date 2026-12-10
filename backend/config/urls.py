"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
"""
from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView
from authentication.views import unified_login, unified_logout
from authentication.demo_views import demo_control_centre, run_demo_verification

urlpatterns = [
    path('admin/demo/', demo_control_centre, name='demo_control_centre'),
    path('admin/demo/verify/', run_demo_verification, name='run_demo_verification'),
    path('admin/', admin.site.urls),
    path('login/', unified_login, name='login'),
    path('logout/', unified_logout, name='logout'),
    
    # Web Portals
    path('invigilator/', include('invigilators.urls')),
    path('student/', include('academics.student_urls')),
    path('results/', include('academics.results_urls')),
    path('scheduling/', include('scheduling.web_urls')),
    path('officer/', include('academics.officer_urls')),
    path('', RedirectView.as_view(url='/login/', permanent=False)),

    # REST APIs
    path('api/auth/', include('authentication.urls')),
    path('api/academics/', include('academics.urls')),
    path('api/locations/', include('locations.urls')),
    path('api/scheduling/', include('scheduling.urls')),
    path('api/invigilators/', include('invigilators.api_urls')),
    path('api/malpractice/', include('malpractice.urls')),
    path('api-auth/', include('rest_framework.urls')),
]
