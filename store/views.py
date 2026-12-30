from decimal import Decimal, InvalidOperation
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from .models import Product, Sale, SaleItem


PRICE_TYPES = {"purchase", "wholesale", "retail"}


def _to_int(value: str, default: int = 0) -> int:
    try:
        parsed = Decimal(str(value))
        parsed_int = int(parsed)
        return max(parsed_int, 0)
    except (TypeError, ValueError, InvalidOperation):
        return default


def _normalize_header(value) -> str:
    if value is None:
        return ""
    return str(value).strip().lower().replace(" ", "_")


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


@login_required
def products_list(request: HttpRequest) -> HttpResponse:
    products = Product.objects.all()
    return render(request, "store/products_list.html", {"products": products})


@login_required
def products_export(request: HttpRequest) -> HttpResponse:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Products"

    headers = ["name", "purchase_price", "wholesale_price", "retail_price", "is_active"]
    sheet.append(headers)

    for product in Product.objects.all().order_by("name"):
        sheet.append(
            [
                product.name,
                product.purchase_price,
                product.wholesale_price,
                product.retail_price,
                product.is_active,
            ]
        )

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = 'attachment; filename="products_export.xlsx"'
    workbook.save(response)
    return response


@login_required
def products_import(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        upload = request.FILES.get("excel_file")
        if not upload:
            messages.error(request, "Please choose an Excel file first.")
            return render(request, "store/product_import.html")

        if not upload.name.lower().endswith(".xlsx"):
            messages.error(request, "Only .xlsx files are supported.")
            return render(request, "store/product_import.html")

        try:
            workbook = load_workbook(upload, data_only=True)
            sheet = workbook.active
        except Exception:
            messages.error(request, "Could not read the Excel file. Please upload a valid .xlsx file.")
            return render(request, "store/product_import.html")

        rows = list(sheet.iter_rows(values_only=True))
        if not rows:
            messages.error(request, "Excel file is empty.")
            return render(request, "store/product_import.html")

        headers = [_normalize_header(col) for col in rows[0]]
        required = {"name", "purchase_price", "wholesale_price", "retail_price"}

        if not required.issubset(set(headers)):
            messages.error(
                request,
                "Missing required columns. Required: name, purchase_price, wholesale_price, retail_price",
            )
            return render(request, "store/product_import.html")

        col_index = {header: idx for idx, header in enumerate(headers) if header}

        created = 0
        updated = 0
        skipped = 0

        with transaction.atomic():
            for row in rows[1:]:
                name_value = row[col_index["name"]] if col_index["name"] < len(row) else None
                name = str(name_value).strip() if name_value is not None else ""
                if not name:
                    skipped += 1
                    continue

                purchase_raw = row[col_index["purchase_price"]] if col_index["purchase_price"] < len(row) else 0
                wholesale_raw = row[col_index["wholesale_price"]] if col_index["wholesale_price"] < len(row) else 0
                retail_raw = row[col_index["retail_price"]] if col_index["retail_price"] < len(row) else 0

                is_active = True
                if "is_active" in col_index and col_index["is_active"] < len(row):
                    active_raw = row[col_index["is_active"]]
                    active_text = str(active_raw).strip().lower() if active_raw is not None else ""
                    is_active = active_text not in {"0", "false", "no", "inactive"}

                product = Product.objects.filter(name__iexact=name).first()
                if product:
                    product.name = name
                    product.purchase_price = _to_int(purchase_raw, product.purchase_price)
                    product.wholesale_price = _to_int(wholesale_raw, product.wholesale_price)
                    product.retail_price = _to_int(retail_raw, product.retail_price)
                    product.is_active = is_active
                    product.save()
                    updated += 1
                else:
                    Product.objects.create(
                        name=name,
                        purchase_price=_to_int(purchase_raw),
                        wholesale_price=_to_int(wholesale_raw),
                        retail_price=_to_int(retail_raw),
                        is_active=is_active,
                    )
                    created += 1

        messages.success(
            request,
            f"Import complete. Created: {created}, Updated: {updated}, Skipped: {skipped}",
        )
        return redirect("store:products_list")

    return render(request, "store/product_import.html")


@login_required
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


@login_required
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


@login_required
def new_sale(request: HttpRequest) -> HttpResponse:
    products_data = _products_data()

    if request.method == "POST":
        customer_name = request.POST.get("customer_name", "").strip() or None
        notes = request.POST.get("notes", "").strip() or None
        is_paid = request.POST.get("is_paid") == "on"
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
            sale = Sale.objects.create(
                customer_name=customer_name,
                notes=notes,
                grand_total=0,
                is_paid=is_paid,
                paid_at=timezone.localtime() if is_paid else None,
            )
            grand_total = _apply_sale_items(sale, item_specs)

            if grand_total <= 0:
                transaction.set_rollback(True)
                messages.error(request, "Please enter quantity greater than 0 for selected product(s).")
                return render(request, "store/new_sale.html", {"products_data": products_data})

        return redirect(reverse("store:receipt", kwargs={"sale_id": sale.id}))

    return render(request, "store/new_sale.html", {"products_data": products_data})


@login_required
def receipt_edit(request: HttpRequest, sale_id: int) -> HttpResponse:
    sale = get_object_or_404(Sale.objects.prefetch_related("items__product"), pk=sale_id)

    if request.method == "POST":
        sale.customer_name = request.POST.get("customer_name", "").strip() or None
        sale.notes = request.POST.get("notes", "").strip() or None
        is_paid = request.POST.get("is_paid") == "on"
        sale.is_paid = is_paid
        sale.paid_at = timezone.localtime() if is_paid else None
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


@login_required
def receipts_list(request: HttpRequest) -> HttpResponse:
    sales = Sale.objects.all().order_by("-created_at")
    return render(request, "store/receipts_list.html", {"sales": sales})


@login_required
def unpaid_receipts(request: HttpRequest) -> HttpResponse:
    sales = Sale.objects.filter(is_paid=False).order_by("-created_at")
    return render(request, "store/unpaid_receipts.html", {"sales": sales})


@login_required
def mark_receipt_paid(request: HttpRequest, sale_id: int) -> HttpResponse:
    sale = get_object_or_404(Sale, pk=sale_id)
    if request.method == "POST":
        sale.is_paid = True
        sale.paid_at = timezone.localtime()
        sale.save(update_fields=["is_paid", "paid_at"])
        messages.success(request, "Marked as paid.")
    return redirect("store:unpaid_receipts")


@login_required
def receipt(request: HttpRequest, sale_id: int) -> HttpResponse:
    sale = get_object_or_404(Sale.objects.prefetch_related("items__product"), pk=sale_id)
    return render(request, "store/receipt.html", {"sale": sale})


def _report_period_data(period: str):
    if period not in {"week", "month", "year"}:
        period = "month"

    now = timezone.localtime()
    week_start = (now - timedelta(days=now.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    year_start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)

    start_by_period = {
        "week": week_start,
        "month": month_start,
        "year": year_start,
    }
    start = start_by_period[period]

    week_total = Sale.objects.filter(created_at__gte=week_start).aggregate(total=Sum("grand_total"))["total"] or 0
    month_total = Sale.objects.filter(created_at__gte=month_start).aggregate(total=Sum("grand_total"))["total"] or 0
    year_total = Sale.objects.filter(created_at__gte=year_start).aggregate(total=Sum("grand_total"))["total"] or 0

    item_totals = (
        SaleItem.objects.filter(sale__created_at__gte=start)
        .values("product__name")
        .annotate(total_quantity=Sum("quantity"), total_amount=Sum("line_total"))
        .order_by("product__name")
    )

    return {
        "period": period,
        "week_total": week_total,
        "month_total": month_total,
        "year_total": year_total,
        "item_totals": item_totals,
    }


@login_required
def sales_report(request: HttpRequest) -> HttpResponse:
    period = request.GET.get("period", "month")
    report_data = _report_period_data(period)

    return render(
        request,
        "store/sales_report.html",
        report_data,
    )


@login_required
def sales_report_export(request: HttpRequest) -> HttpResponse:
    period = request.GET.get("period", "month")
    report_data = _report_period_data(period)

    workbook = Workbook()
    summary_sheet = workbook.active
    summary_sheet.title = "Summary"
    summary_sheet.append(["Metric", "Value"])
    summary_sheet.append(["Week Total Sale", report_data["week_total"]])
    summary_sheet.append(["Month Total Sale", report_data["month_total"]])
    summary_sheet.append(["Year Total Sale", report_data["year_total"]])
    summary_sheet.append(["Selected Item Period", report_data["period"].title()])

    items_sheet = workbook.create_sheet("Item Totals")
    items_sheet.append(["Item", "Total Quantity", "Total Amount", "Period"])
    for row in report_data["item_totals"]:
        items_sheet.append(
            [
                row["product__name"],
                row["total_quantity"],
                row["total_amount"],
                report_data["period"].title(),
            ]
        )

    filename = f"sales_report_{report_data['period']}.xlsx"
    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    workbook.save(response)
    return response
