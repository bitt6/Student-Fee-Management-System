"""System endpoints. Student and payment APIs will be added after authentication."""
from flask import Blueprint, jsonify

api_bp = Blueprint("api", __name__)


@api_bp.get("/health")
def health():
    return jsonify({"status": "ok", "service": "web"})
