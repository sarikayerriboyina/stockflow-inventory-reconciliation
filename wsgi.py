"""Cloud WSGI entry point. Set DEMO_MODE=1 for fictional-data demo."""
import os
from app import create_app
app=create_app(demo=os.environ.get("DEMO_MODE","1")=="1")
