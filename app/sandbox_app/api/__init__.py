from flask import Blueprint

bp = Blueprint('api', __name__)

from sandbox_app.api import routes  # noqa: F401, E402
