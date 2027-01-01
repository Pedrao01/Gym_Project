from django.contrib import admin

from .models import Payment, Plan

# Register your models here.
admin.site.register(Plan)
admin.site.register(Payment)
