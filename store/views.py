from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from .models import Product, Sale, SaleItem


PRICE_TYPES = {"purchase", "wholesale", "retail"}


def _to_decimal(value: str, default: Decimal = Decimal("0.00")) -> Decimal:
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return default


def _to_int(value: str, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def products_list(request: HttpRequest) -> HttpResponse:
    products = Product.objects.all()
    return render(request, "store/products_list.html", {"products": products})


def product_new(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        sku = request.POST.get("sku", "").strip() or None

        if not name:
            messages.error(request, "Product name is required.")
            return render(request, "store/product_form.html", {"product": None})

        if sku and Product.objects.filter(sku=sku).exists():
            messages.error(request, "SKU must be unique.")
            return render(request, "store/product_form.html", {"product": None})

        Product.objects.create(
            name=name,
            sku=sku,
            purchase_price=_to_decimal(request.POST.get("purchase_price")),
            wholesale_price=_to_decimal(request.POST.get("wholesale_price")),
            retail_price=_to_decimal(request.POST.get("retail_price")),
            stock_qty=_to_int(request.POST.get("stock_qty"), 0),
            is_active=request.POST.get("is_active") == "on",
        )
        messages.success(request, "Product created successfully.")
        return redirect("store:products_list")

    return render(request, "store/product_form.html", {"product": None})


def product_edit(request: HttpRequest, product_id: int) -> HttpResponse:
    product = get_object_or_404(Product, pk=product_id)

    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        sku = request.POST.get("sku", "").strip() or None

        if not name:
            messages.error(request, "Product name is required.")
            return render(request, "store/product_form.html", {"product": product})

        if sku and Product.objects.filter(sku=sku).exclude(pk=product.pk).exists():
            messages.error(request, "SKU must be unique.")
            return render(request, "store/product_form.html", {"product": product})

        product.name = name
        product.sku = sku
        product.purchase_price = _to_decimal(request.POST.get("purchase_price"), product.purchase_price)
        product.wholesale_price = _to_decimal(request.POST.get("wholesale_price"), product.wholesale_price)
        product.retail_price = _to_decimal(request.POST.get("retail_price"), product.retail_price)
        product.stock_qty = _to_int(request.POST.get("stock_qty"), product.stock_qty)
        product.is_active = request.POST.get("is_active") == "on"
        product.save()

        messages.success(request, "Product updated successfully.")
        return redirect("store:products_list")

    return render(request, "store/product_form.html", {"product": product})


def new_sale(request: HttpRequest) -> HttpResponse:
    products = Product.objects.filter(is_active=True).order_by("name")

    if request.method == "POST":
        customer_name = request.POST.get("customer_name", "").strip() or None
        notes = request.POST.get("notes", "").strip() or None

        with transaction.atomic():
            sale = Sale.objects.create(customer_name=customer_name, notes=notes, grand_total=Decimal("0.00"))
            grand_total = Decimal("0.00")
            has_item = False

            for product in products:
                qty_raw = request.POST.get(f"qty_{product.id}", "0").strip()
                price_type = request.POST.get(f"price_type_{product.id}", "retail")

                quantity = _to_decimal(qty_raw, Decimal("0.00"))
                if quantity <= 0:
                    continue

                if price_type not in PRICE_TYPES:
                    price_type = "retail"

                unit_price = getattr(product, f"{price_type}_price", product.retail_price)
                line_total = (quantity * unit_price).quantize(Decimal("0.01"))
                grand_total += line_total

                SaleItem.objects.create(
                    sale=sale,
                    product=product,
                    quantity=quantity,
                    price_type=price_type,
                    unit_price=unit_price,
                    line_total=line_total,
                )
                has_item = True

            if not has_item:
                transaction.set_rollback(True)
                messages.error(request, "Please enter quantity for at least one product.")
                return render(request, "store/new_sale.html", {"products": products})

            sale.grand_total = grand_total
            sale.save(update_fields=["grand_total"])

        return redirect(reverse("store:receipt", kwargs={"sale_id": sale.id}))

    return render(request, "store/new_sale.html", {"products": products})


def receipt(request: HttpRequest, sale_id: int) -> HttpResponse:
    sale = get_object_or_404(Sale.objects.prefetch_related("items__product"), pk=sale_id)
    return render(request, "store/receipt.html", {"sale": sale})
