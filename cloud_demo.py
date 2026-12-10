"""Use the normal M-Flow application with two fixed demo accounts."""
import os
from pathlib import Path

from flask import request


def verify_demo_settings():
    database = Path(os.environ.get('M_FLOW_DATABASE', ''))
    if (os.environ.get('M_FLOW_CLOUD_DEMO') != '1' or os.environ.get('M_FLOW_DATABASE_BACKEND') != 'sqlite'
            or not database.is_absolute() or database.name != 'mflow-defense-demo.db'):
        raise RuntimeError('The demo requires its own disposable SQLite database.')


verify_demo_settings()

from app import app, render_error_page

app.config['MAIL_SETTINGS'] = None


@app.before_request
def restrict_demo_accounts():
    if (request.endpoint in {'register', 'teacher_register', 'forgot_password', 'reset_password_page',
                             'confirm_email_page', 'profile_email'}
            or request.endpoint == 'profile' and request.method == 'POST'):
        return render_error_page('Демо M-Flow', 'Для показа используйте выданный демо-аккаунт.', 403)
