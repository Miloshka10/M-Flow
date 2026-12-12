"""Verify the disposable presentation site locally. No network or provider calls."""
from contextlib import closing
import os
from pathlib import Path
import secrets
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def verify():
    password = secrets.token_urlsafe(24)
    with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
        'M_FLOW_CLOUD_DEMO': '1', 'M_FLOW_CLOUD_DEMO_PASSWORD': password,
        'M_FLOW_SECRET_KEY': secrets.token_urlsafe(32), 'M_FLOW_DATABASE_BACKEND': 'sqlite',
        'M_FLOW_DATABASE': str(Path(temp) / 'mflow-defense-demo.db'), 'M_FLOW_REVIEW_PROVIDER': 'groq',
        'M_FLOW_GROQ_API_KEY': 'offline-no-requests', 'M_FLOW_TEACHER_USER': '', 'M_FLOW_TEACHER_PASSWORD': '',
    }):
        from seed_cloud_demo import seed, get_db
        from cloud_demo import app

        app.config.update(TESTING=True, SESSION_COOKIE_SECURE=False)
        seed()
        seed()
        with closing(get_db()) as db:
            assert db.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 2
            assert db.execute('SELECT COUNT(*) FROM projects').fetchone()[0] == 2
            assert db.execute('SELECT COUNT(*) FROM submission_analyses').fetchone()[0] == 0

        def sign_in(role):
            client = app.test_client()
            path = '/login' if role == 'student' else '/teacher/login'
            assert client.get(path).status_code == 200
            with client.session_transaction() as session:
                token = session['csrf_token']
            assert client.post(path, data=dict(username='demo-' + role, password=password, csrf_token=token)).status_code == 302
            return client

        student, teacher = sign_in('student'), sign_in('teacher')
        for path in ('/register', '/teacher/register', '/forgot-password', '/profile/email'):
            assert student.get(path).status_code == 403, path
        review = '/teacher/review?work=stage-1-2'
        page = teacher.get(review)
        assert page.status_code == 200 and 'cloud_consent' in page.text and 'sensor-card.png' in page.text
        assert 'cloud_consent' not in student.get(review).text
        assert 'Репетиция с таймером' in student.get('/project/2/preparation').text
        assert '41 / 45' in student.get('/project/2/finish').text
        assert '41 / 45' not in teacher.get('/project/2/finish').text
        assert 'bike-demo.pdf' in student.get('/project/2/passport').text
        assert 'bike-demo.mp4' in student.get('/project/2/defense').text
        for ext, mime in [('pdf', 'application/pdf'), ('mp4', 'video/mp4')]:
            with student.get('/static/bike-demo.' + ext) as response:
                assert response.status_code == 200 and response.mimetype == mime
        print('PASS: isolated demo, both roles, review consent, rehearsal, personal grade and media.')


if __name__ == '__main__':
    verify()
