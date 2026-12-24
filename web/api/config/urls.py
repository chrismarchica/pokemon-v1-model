from django.urls import include, path, re_path

from battles.views import page

urlpatterns = [
    path("api/", include("battles.urls")),
    re_path(r"^(?!api(?:/|$)).*$", page),  # every other path is the single-page app
]
