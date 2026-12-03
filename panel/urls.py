from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path
from . import views

urlpatterns = [
    path("", views.sites, name="sites"),
    path("style.css", views.stylesheet, name="style"),
    path(
        "login/",
        LoginView.as_view(template_name="login.html", redirect_authenticated_user=True),
        name="login",
    ),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("sites/<str:domain>/", views.detail, name="site"),
    path("sites/<str:domain>/action/", views.action, name="action"),
    path("imports/", views.imports, name="imports"),
    path("imports/toolkit.zip", views.toolkit, name="toolkit"),
    path("imports/<uuid:pk>/", views.review, name="review"),
    path("imports/<uuid:pk>/sites/<str:domain>/", views.checklist, name="checklist"),
    path("imports/<uuid:pk>/apply/", views.apply_import, name="apply"),
    path("imports/<uuid:pk>/manifest.json", views.download, name="download"),
]
