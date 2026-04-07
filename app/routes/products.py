from decimal import Decimal, InvalidOperation

from flask import Blueprint, flash, redirect, render_template, request, url_for

from .. import db
from ..models import Product

bp = Blueprint("products", __name__, url_prefix="/products")


def _to_money(value, default=0):
    try:
        return float(Decimal(str(value)).quantize(Decimal("0.01")))
    except (InvalidOperation, ValueError):
        return float(default)


def _to_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@bp.route("/")
def list_products():
    products = Product.query.order_by(Product.name.asc()).all()
    return render_template("products_list.html", products=products)


@bp.route("/new", methods=["GET", "POST"])
def create_product():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        sku = request.form.get("sku", "").strip() or None

        if not name:
            flash("Product name is required.", "error")
            return render_template("product_form.html", product=None)

        if sku and Product.query.filter_by(sku=sku).first():
            flash("SKU must be unique.", "error")
            return render_template("product_form.html", product=None)

        product = Product(
            name=name,
            sku=sku,
            purchase_price=_to_money(request.form.get("purchase_price")),
            wholesale_price=_to_money(request.form.get("wholesale_price")),
            retail_price=_to_money(request.form.get("retail_price")),
            stock_qty=_to_int(request.form.get("stock_qty"), 0),
            is_active=request.form.get("is_active") == "on",
        )
        db.session.add(product)
        db.session.commit()
        flash("Product created successfully.", "success")
        return redirect(url_for("products.list_products"))

    return render_template("product_form.html", product=None)


@bp.route("/<int:product_id>/edit", methods=["GET", "POST"])
def edit_product(product_id):
    product = Product.query.get_or_404(product_id)

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        sku = request.form.get("sku", "").strip() or None

        if not name:
            flash("Product name is required.", "error")
            return render_template("product_form.html", product=product)

        if sku:
            existing = Product.query.filter_by(sku=sku).first()
            if existing and existing.id != product.id:
                flash("SKU must be unique.", "error")
                return render_template("product_form.html", product=product)

        product.name = name
        product.sku = sku
        product.purchase_price = _to_money(request.form.get("purchase_price"), product.purchase_price)
        product.wholesale_price = _to_money(request.form.get("wholesale_price"), product.wholesale_price)
        product.retail_price = _to_money(request.form.get("retail_price"), product.retail_price)
        product.stock_qty = _to_int(request.form.get("stock_qty"), product.stock_qty)
        product.is_active = request.form.get("is_active") == "on"

        db.session.commit()
        flash("Product updated successfully.", "success")
        return redirect(url_for("products.list_products"))

    return render_template("product_form.html", product=product)
