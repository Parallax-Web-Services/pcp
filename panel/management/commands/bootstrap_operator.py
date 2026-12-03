import sys
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = "Create the initial operator once, reading its password from standard input."

    def handle(self, *args, **options):
        password = sys.stdin.readline().strip()
        if len(password) < 24:
            raise CommandError("The initial password needs at least 24 characters.")
        with transaction.atomic():
            user, created = get_user_model().objects.get_or_create(
                username="operator", defaults={"is_staff": True}
            )
            if created:
                user.set_password(password)
                user.save(update_fields=["password"])
