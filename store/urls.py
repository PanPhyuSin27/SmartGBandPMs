from django.urls import path

from . import views

app_name = "store"

urlpatterns = [
    path("", views.new_sale, name="home"),
    path("sales/new/", views.new_sale, name="new_sale"),
    path("sales/receipts/", views.receipts_list, name="receipts_list"),
    path("sales/receipt/<int:sale_id>/", views.receipt, name="receipt"),
    path("sales/receipt/<int:sale_id>/edit/", views.receipt_edit, name="receipt_edit"),
    path("products/", views.products_list, name="products_list"),
    path("products/import/", views.products_import, name="products_import"),
    path("products/new/", views.product_new, name="product_new"),
    path("products/<int:product_id>/edit/", views.product_edit, name="product_edit"),
]
