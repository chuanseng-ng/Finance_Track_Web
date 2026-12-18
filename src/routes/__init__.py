"""This module registers all the blueprints in the application."""

from __future__ import annotations

from flask import Flask

from .budget_routes import budget_bp
from .expense_routes import expense_bp
from .export_routes import export_bp
from .health_routes import health_bp
from .index_routes import index_bp
from .plot_routes import plot_bp
from .recurring_routes import recurring_bp
from .salary_routes import salary_bp
from .trash_routes import trash_bp
from .vendor_routes import vendor_bp


def register_blueprints(app: Flask) -> None:
    """Function to register all the blueprints in the application"""
    app.register_blueprint(expense_bp)
    app.register_blueprint(recurring_bp)
    app.register_blueprint(salary_bp)
    app.register_blueprint(plot_bp)
    app.register_blueprint(index_bp)
    app.register_blueprint(budget_bp)
    app.register_blueprint(export_bp)
    app.register_blueprint(health_bp)
    app.register_blueprint(vendor_bp)
    app.register_blueprint(trash_bp)
