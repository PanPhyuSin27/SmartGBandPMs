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


def _products_data_queryset():
    return Product.objects.filter(is_active=True).order_by("name")


def _products_data():
    products = _products_data_queryset()
    return list(products.values("id", "name", "purchase_price", "wholesale_price", "retail_price"))


def _sale_form_context(sale=None):
    context = {"products_data": _products_data()}
    if sale is not None:
        sale_items = sale.items.select_related("product").all()
        context["sale"] = sale
        context["existing_items"] = [
            {
                "id": item.id,
                "product_id": item.product_id,
                "name": item.product.name,
                "purchase_price": item.product.purchase_price,
                "wholesale_price": item.product.wholesale_price,
                "retail_price": item.product.retail_price,
                "price_type": item.price_type,
                "quantity": item.quantity,
            }
            for item in sale_items
        ]
    return context


def _apply_sale_items(sale: Sale, item_specs: list[dict[str, str]], existing_items=None):
    referenced_product_ids = set()
    for spec in item_specs:
        referenced_product_ids.add(_to_int(spec.get("product_id"), 0))

    if existing_items is not None:
        for sale_item in existing_items:
            referenced_product_ids.add(sale_item.product_id)

    referenced_product_ids.discard(0)

    products = Product.objects.filter(id__in=referenced_product_ids)
    product_map = {product.id: product for product in products}
    existing_map = {item.id: item for item in (existing_items or [])}
    keep_item_ids = set()
    grand_total = 0

    for spec in item_specs:
        product_id = _to_int(spec.get("product_id"), 0)
        quantity = _to_int(spec.get("quantity"), 0)
        price_type = spec.get("price_type", "retail")
        existing_item_id = _to_int(spec.get("sale_item_id"), 0)

        if product_id <= 0 or quantity <= 0:
            continue

        product = product_map.get(product_id)
        if not product:
            continue

        if price_type not in PRICE_TYPES:
            price_type = "retail"

        unit_price = getattr(product, f"{price_type}_price", product.retail_price)
        line_total = quantity * unit_price
        grand_total += line_total

        if existing_item_id and existing_item_id in existing_map:
            sale_item = existing_map[existing_item_id]
            sale_item.product = product
            sale_item.quantity = quantity
            sale_item.price_type = price_type
            sale_item.unit_price = unit_price
            sale_item.line_total = line_total
            sale_item.save()
            keep_item_ids.add(sale_item.id)
        else:
            sale_item = sale.items.create(
                product=product,
                quantity=quantity,
                price_type=price_type,
                unit_price=unit_price,
                line_total=line_total,
            )
            keep_item_ids.add(sale_item.id)

    if existing_items is not None:
        for sale_item in existing_items:
            if sale_item.id not in keep_item_ids:
                sale_item.delete()

    sale.grand_total = grand_total
    sale.save(update_fields=["grand_total"])
    return grand_total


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
    products_data = _products_data()

    if request.method == "POST":
        customer_name = request.POST.get("customer_name", "").strip() or None
        notes = request.POST.get("notes", "").strip() or None
        item_specs = []
        selected_ids = request.POST.getlist("product_ids")
        for product_id in selected_ids:
            item_specs.append(
                {
                    "product_id": product_id,
                    "quantity": request.POST.get(f"qty_{product_id}", "0").strip(),
                    "price_type": request.POST.get(f"price_type_{product_id}", "retail"),
                }
            )

        if not item_specs:
            messages.error(request, "Please select at least one product.")
            return render(request, "store/new_sale.html", {"products_data": products_data})

        with transaction.atomic():
            sale = Sale.objects.create(customer_name=customer_name, notes=notes, grand_total=0)
            grand_total = _apply_sale_items(sale, item_specs)

            if grand_total <= 0:
                transaction.set_rollback(True)
                messages.error(request, "Please enter quantity greater than 0 for selected product(s).")
                return render(request, "store/new_sale.html", {"products_data": products_data})

        return redirect(reverse("store:receipt", kwargs={"sale_id": sale.id}))

    return render(request, "store/new_sale.html", {"products_data": products_data})


def receipt_edit(request: HttpRequest, sale_id: int) -> HttpResponse:
    sale = get_object_or_404(Sale.objects.prefetch_related("items__product"), pk=sale_id)

    if request.method == "POST":
        sale.customer_name = request.POST.get("customer_name", "").strip() or None
        sale.notes = request.POST.get("notes", "").strip() or None
        item_specs = []
        selected_ids = request.POST.getlist("product_ids")
        for product_id in selected_ids:
            item_specs.append(
                {
                    "sale_item_id": request.POST.get(f"sale_item_id_{product_id}", "0"),
                    "product_id": product_id,
                    "quantity": request.POST.get(f"qty_{product_id}", "0").strip(),
                    "price_type": request.POST.get(f"price_type_{product_id}", "retail"),
                }
            )

        with transaction.atomic():
            existing_items = list(sale.items.select_related("product").all())
            grand_total = _apply_sale_items(sale, item_specs, existing_items=existing_items)

            if grand_total <= 0:
                transaction.set_rollback(True)
                messages.error(request, "At least one product with quantity greater than 0 is required.")
                return render(request, "store/receipt_edit.html", _sale_form_context(sale))

        messages.success(request, "Receipt updated successfully.")
        return redirect(reverse("store:receipt", kwargs={"sale_id": sale.id}))

    return render(request, "store/receipt_edit.html", _sale_form_context(sale))


def receipts_list(request: HttpRequest) -> HttpResponse:
    sales = Sale.objects.all().order_by("-created_at")
    return render(request, "store/receipts_list.html", {"sales": sales})


def receipt(request: HttpRequest, sale_id: int) -> HttpResponse:
    sale = get_object_or_404(Sale.objects.prefetch_related("items__product"), pk=sale_id)
    return render(request, "store/receipt.html", {"sale": sale})
