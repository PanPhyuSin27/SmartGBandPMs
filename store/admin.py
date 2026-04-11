from django.contrib import admin

from .models import Product, Sale, SaleItem


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "purchase_price", "wholesale_price", "retail_price", "is_active")
    search_fields = ("name",)
    list_filter = ("is_active",)


class SaleItemInline(admin.TabularInline):
    model = SaleItem
    extra = 0


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    list_display = ("id", "created_at", "customer_name", "grand_total")
    inlines = [SaleItemInline]
