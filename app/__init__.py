from flask import Flask, redirect, url_for
from flask_sqlalchemy import SQLAlchemy
import os

db = SQLAlchemy()


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev"),
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "DATABASE_URL", "sqlite:///" + os.path.join(app.instance_path, "app.db")
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )

    try:
        os.makedirs(app.instance_path)
    except OSError:
        pass

    db.init_app(app)

    # Import models so SQLAlchemy is aware of all tables before create_all.
    from . import models  # noqa: F401

    # Register blueprints
    from .routes.products import bp as products_bp
    from .routes.sales import bp as sales_bp

    app.register_blueprint(products_bp)
    app.register_blueprint(sales_bp)

    @app.get("/")
    def home():
        return redirect(url_for("sales.new_sale"))

    # Create DB tables if they don't exist
    with app.app_context():
        db.create_all()

    return app
