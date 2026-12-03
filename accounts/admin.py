from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User

# UserAdmin gives the admin site proper password hashing and permission screens
admin.site.register(User, UserAdmin)
