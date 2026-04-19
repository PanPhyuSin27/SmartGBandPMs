from django.urls import path

from . import views

app_name = "store"

urlpatterns = [
    path("", views.new_sale, name="home"),
    path("sales/new/", views.new_sale, name="new_sale"),
    path("sales/report/", views.sales_report, name="sales_report"),
    path("sales/report/export/", views.sales_report_export, name="sales_report_export"),
    path("sales/receipts/", views.receipts_list, name="receipts_list"),
    path("sales/receipts/unpaid/", views.unpaid_receipts, name="unpaid_receipts"),
    path("sales/receipts/<int:sale_id>/paid/", views.mark_receipt_paid, name="mark_receipt_paid"),
    path("sales/receipt/<int:sale_id>/", views.receipt, name="receipt"),
    path("sales/receipt/<int:sale_id>/edit/", views.receipt_edit, name="receipt_edit"),
    path("products/", views.products_list, name="products_list"),
    path("products/import/", views.products_import, name="products_import"),
    path("products/export/", views.products_export, name="products_export"),
    path("products/new/", views.product_new, name="product_new"),
    path("products/<int:product_id>/edit/", views.product_edit, name="product_edit"),
]
