from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """
    The project's user model. It behaves exactly like Django's default for now.
    Add fields here later (for example a student/teacher role).
    """
