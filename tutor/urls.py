from django.urls import path

from . import views

# No trailing slashes, to match the URLs the existing frontend calls
urlpatterns = [
    path("health", views.HealthView.as_view(), name="health"),
]
