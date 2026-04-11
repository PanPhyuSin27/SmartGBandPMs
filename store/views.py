from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from .models import Product, Sale, SaleItem


PRICE_TYPES = {"purchase", "wholesale", "retail"}


def _to_int(value: str, default: int = 0) -> int:
    try:
        parsed = Decimal(str(value))
        parsed_int = int(parsed)
        return max(parsed_int, 0)
    except (TypeError, ValueError, InvalidOperation):
        return default


def products_list(request: HttpRequest) -> HttpResponse:
    products = Product.objects.all()
    return render(request, "store/products_list.html", {"products": products})


def product_new(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        name = request.POST.get("name", "").strip()

        if not name:
            messages.error(request, "Product name is required.")
            return render(request, "store/product_form.html", {"product": None})

        Product.objects.create(
            name=name,
            purchase_price=_to_int(request.POST.get("purchase_price")),
            wholesale_price=_to_int(request.POST.get("wholesale_price")),
            retail_price=_to_int(request.POST.get("retail_price")),
            is_active=request.POST.get("is_active") == "on",
        )
        messages.success(request, "Product created successfully.")
        return redirect("store:products_list")

    return render(request, "store/product_form.html", {"product": None})


def product_edit(request: HttpRequest, product_id: int) -> HttpResponse:
    product = get_object_or_404(Product, pk=product_id)

    if request.method == "POST":
        name = request.POST.get("name", "").strip()

        if not name:
            messages.error(request, "Product name is required.")
            return render(request, "store/product_form.html", {"product": product})

        product.name = name
        product.purchase_price = _to_int(request.POST.get("purchase_price"), product.purchase_price)
        product.wholesale_price = _to_int(request.POST.get("wholesale_price"), product.wholesale_price)
        product.retail_price = _to_int(request.POST.get("retail_price"), product.retail_price)
        product.is_active = request.POST.get("is_active") == "on"
        product.save()

        messages.success(request, "Product updated successfully.")
        return redirect("store:products_list")

    return render(request, "store/product_form.html", {"product": product})


def new_sale(request: HttpRequest) -> HttpResponse:
    products = Product.objects.filter(is_active=True).order_by("name")
    products_data = list(
        products.values("id", "name", "purchase_price", "wholesale_price", "retail_price")
    )

    if request.method == "POST":
        customer_name = request.POST.get("customer_name", "").strip() or None
        notes = request.POST.get("notes", "").strip() or None
        selected_ids = request.POST.getlist("product_ids")

        parsed_ids = []
        for product_id in selected_ids:
            parsed_id = _to_int(product_id, -1)
            if parsed_id > 0:
                parsed_ids.append(parsed_id)

        if not parsed_ids:
            messages.error(request, "Please select at least one product.")
            return render(
                request,
                "store/new_sale.html",
                {"products_data": products_data},
            )

        with transaction.atomic():
            sale = Sale.objects.create(customer_name=customer_name, notes=notes, grand_total=0)
            grand_total = 0
            has_item = False

            selected_products = Product.objects.filter(is_active=True, id__in=parsed_ids)

            for product in selected_products:
                qty_raw = request.POST.get(f"qty_{product.id}", "0").strip()
                price_type = request.POST.get(f"price_type_{product.id}", "retail")

                quantity = _to_int(qty_raw, 0)
                if quantity <= 0:
                    continue

                if price_type not in PRICE_TYPES:
                    price_type = "retail"

                unit_price = getattr(product, f"{price_type}_price", product.retail_price)
                line_total = quantity * unit_price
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
                messages.error(request, "Please enter quantity greater than 0 for selected product(s).")
                return render(
                    request,
                    "store/new_sale.html",
                    {"products_data": products_data},
                )

            sale.grand_total = grand_total
            sale.save(update_fields=["grand_total"])

        return redirect(reverse("store:receipt", kwargs={"sale_id": sale.id}))

    return render(request, "store/new_sale.html", {"products_data": products_data})


def receipts_list(request: HttpRequest) -> HttpResponse:
    sales = Sale.objects.all().order_by("-created_at")
    return render(request, "store/receipts_list.html", {"sales": sales})


def receipt(request: HttpRequest, sale_id: int) -> HttpResponse:
    sale = get_object_or_404(Sale.objects.prefetch_related("items__product"), pk=sale_id)
    return render(request, "store/receipt.html", {"sale": sale})
