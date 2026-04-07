from decimal import Decimal, InvalidOperation

from flask import Blueprint, flash, redirect, render_template, request, url_for

from .. import db
from ..models import Product, Sale, SaleItem

bp = Blueprint("sales", __name__, url_prefix="/sales")


@bp.route("/")
def index():
    return redirect(url_for("sales.new_sale"))


@bp.route("/new", methods=["GET", "POST"])
def new_sale():
    products = Product.query.filter_by(is_active=True).order_by(Product.name.asc()).all()

    if request.method == "POST":
        customer_name = request.form.get("customer_name", "").strip() or None
        notes = request.form.get("notes", "").strip() or None

        sale = Sale(customer_name=customer_name, notes=notes, grand_total=0.0)
        db.session.add(sale)

        grand_total = Decimal("0.00")
        has_item = False

        for product in products:
            qty_raw = request.form.get(f"qty_{product.id}", "0").strip()
            price_type = request.form.get(f"price_type_{product.id}", "retail")

            try:
                quantity = Decimal(qty_raw)
            except (InvalidOperation, ValueError):
                quantity = Decimal("0")

            if quantity <= 0:
                continue

            if price_type not in {"purchase", "wholesale", "retail"}:
                price_type = "retail"

            unit_price = Decimal("0.00")
            if price_type == "purchase":
                unit_price = Decimal(str(product.purchase_price))
            elif price_type == "wholesale":
                unit_price = Decimal(str(product.wholesale_price))
            else:
                unit_price = Decimal(str(product.retail_price))

            line_total = (quantity * unit_price).quantize(Decimal("0.01"))
            grand_total += line_total

            sale_item = SaleItem(
                sale=sale,
                product=product,
                quantity=float(quantity),
                price_type=price_type,
                unit_price=float(unit_price),
                line_total=float(line_total),
            )
            db.session.add(sale_item)
            has_item = True

        if not has_item:
            db.session.rollback()
            flash("Please enter quantity for at least one product.", "error")
            return render_template("new_sale.html", products=products)

        sale.grand_total = float(grand_total)
        db.session.commit()

        return redirect(url_for("sales.receipt", sale_id=sale.id))

    return render_template("new_sale.html", products=products)


@bp.route("/receipt/<int:sale_id>")
def receipt(sale_id):
    sale = Sale.query.get_or_404(sale_id)
    return render_template("receipt.html", sale=sale)
