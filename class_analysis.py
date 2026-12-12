"""Durable queue for teacher-requested analyses of exact class submissions."""
from contextlib import closing
import logging
import time
from uuid import uuid4
from threading import Lock, Thread

from database import PostgresConnection, begin_project_write, execute_schema, form_database_id
from project_criteria import for_stage
from project_stages import STAGES, STAGE_DESCRIPTIONS
import submission_analysis as analysis
from submission_attachments import attachment_metadata

LABELS = {'queued': 'В очереди', 'running': 'Идёт разбор', 'done': 'Разбор готов',
          'failed': 'Ошибка разбора', 'stale': 'Сдача изменилась'}
LEASE_SECONDS = 300
QUEUE_TTL = 1800

# Use the same scope for listing, accepting a selection and validating a worker result.
ELIGIBLE = """ FROM group_assignments a JOIN learning_groups g ON g.id=a.group_id
    JOIN users teacher ON teacher.id=g.teacher_id AND teacher.role='teacher'
    JOIN group_assignment_projects ap ON ap.assignment_id=a.id
    JOIN learning_group_members m ON m.group_id=g.id AND m.student_id=ap.student_id
    JOIN projects p ON p.id=ap.project_id AND p.owner_id=m.student_id
    JOIN project_members pm ON pm.project_id=p.id AND pm.user_id=g.teacher_id
    JOIN project_stages s ON s.project_id=p.id AND s.state='review'
    JOIN work_history h ON h.project_id=p.id AND h.number=s.number AND h.revision=s.revision
        AND h.kind='stage' AND h.event='submit'
    LEFT JOIN analysis_requests j ON j.teacher_id=g.teacher_id AND j.history_id=h.id
    LEFT JOIN submission_analyses r ON r.teacher_id=g.teacher_id AND r.history_id=h.id
    WHERE a.id=? AND g.teacher_id=? AND g.archived=0"""



CLOUD_BATCH = 5
LOCAL_BATCH = 30
LABELS.update(cancelled='Отменено', interrupted='Обработка прервалась')
_guard = Lock()
_worker = None
_pending = False


def consent_field(model):
    if model != analysis.CLOUD_MODEL:
        return ''
    return ('<label class="analysis-consent"><input type="checkbox" name="cloud_consent" value="1" required>'
            '<span>Разрешаю отправить в Groq текст задания, критерии, замечание и фрагменты работы. '
            'Проверил, что в них нет личных данных.</span></label>')


def initialize(conn):
    # Keep the original table for compatibility with existing dumps and rollback.
    execute_schema(conn, """CREATE TABLE IF NOT EXISTS class_analysis_jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, assignment_id INTEGER NOT NULL REFERENCES group_assignments(id),
        teacher_id INTEGER NOT NULL REFERENCES users(id), history_id INTEGER NOT NULL REFERENCES work_history(id),
        model TEXT NOT NULL, state TEXT NOT NULL, token TEXT NOT NULL DEFAULT '',
        expires INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
        UNIQUE (assignment_id,teacher_id,history_id))""")
    conn.execute('CREATE INDEX IF NOT EXISTS idx_class_analysis_pending ON class_analysis_jobs(state,expires,id)')
    execute_schema(conn, """CREATE TABLE IF NOT EXISTS analysis_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, assignment_id INTEGER REFERENCES group_assignments(id),
        group_id INTEGER REFERENCES learning_groups(id), teacher_id INTEGER NOT NULL REFERENCES users(id),
        history_id INTEGER NOT NULL REFERENCES work_history(id), model TEXT NOT NULL, state TEXT NOT NULL,
        token TEXT NOT NULL DEFAULT '', expires INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
        requested_at INTEGER NOT NULL DEFAULT 0, UNIQUE (teacher_id,history_id))""")
    conn.execute('CREATE INDEX IF NOT EXISTS idx_analysis_requests ON analysis_requests(state,expires,id)')
    # Old jobs were local-only. Never replay a possibly completed request automatically.
    conn.execute("""INSERT INTO analysis_requests(assignment_id,teacher_id,history_id,model,state)
        SELECT assignment_id,teacher_id,history_id,model,'interrupted' FROM class_analysis_jobs
        WHERE state IN ('queued','running','failed') ORDER BY id
        ON CONFLICT(teacher_id,history_id) DO NOTHING""")


def status(row):
    if not row:
        return None
    if row['state'] == 'queued' and row['requested_at'] <= int(time.time()) - QUEUE_TTL:
        return 'interrupted'
    if row['state'] == 'running' and row['expires'] <= int(time.time()):
        return 'interrupted'
    return row['state']


def state_for(conn, history_id, teacher_id):
    return status(conn.execute('SELECT state,expires,requested_at FROM analysis_requests WHERE history_id=? AND teacher_id=?',
                               (history_id, teacher_id)).fetchone())


def available(conn, assignment_id, teacher_id):
    rows = conn.execute('SELECT p.id AS project_id,h.id AS history_id,s.number,j.state,j.expires,j.requested_at,r.history_id AS saved'
                        + ELIGIBLE, (assignment_id, teacher_id))
    return {(r['project_id'], r['number']): dict(r, state='done' if r['saved'] else status(r)) for r in rows}


def enqueue(conn, assignment_id, teacher_id, selections, model, *, group_id=None, consent=False):
    if not model or model != analysis.review_model():
        raise ValueError('Модель недоступна. Проверьте работу вручную.')
    cloud = model == analysis.CLOUD_MODEL
    if cloud and not consent:
        raise ValueError('Подтвердите передачу выбранных фрагментов в Groq.')
    limit = (CLOUD_BATCH if cloud else LOCAL_BATCH) if assignment_id else 1
    if not 1 <= len(selections) <= limit:
        raise ValueError(f'Выберите от 1 до {limit} сдач.')
    ids = {form_database_id(value) for value in selections}
    if isinstance(conn, PostgresConnection):
        conn.execute('SELECT id FROM users WHERE id=? FOR UPDATE', (teacher_id,))
    else:
        conn.execute('BEGIN IMMEDIATE')
    if assignment_id:
        allowed = {r['history_id'] for r in available(conn, assignment_id, teacher_id).values()}
        if not ids <= allowed:
            raise ValueError('Список сдач изменился. Обновите страницу задания.')
    elif not analysis.current_submission(conn, next(iter(ids)), teacher_id):
        raise ValueError('Сдача изменилась. Откройте актуальную версию.')
    now = int(time.time())
    saved = analysis.saved_reports(conn, sorted(ids), teacher_id)
    count = 0
    for history_id in sorted(ids - saved.keys()):
        row = conn.execute('SELECT state,expires,requested_at FROM analysis_requests WHERE teacher_id=? AND history_id=?',
                           (teacher_id, history_id)).fetchone()
        if status(row) in ('queued', 'running', 'done'):
            continue
        if cloud and row and row['requested_at'] > now - 60:
            raise ValueError('Повторный запрос доступен через минуту после запуска.')
        cursor = conn.execute("""INSERT INTO analysis_requests(assignment_id,group_id,teacher_id,history_id,model,state,requested_at)
            VALUES(?,?,?,?,?,'queued',?) ON CONFLICT(teacher_id,history_id) DO UPDATE
            SET state='queued',model=excluded.model,attempts=0,expires=0,token='',requested_at=excluded.requested_at,
                assignment_id=excluded.assignment_id,group_id=excluded.group_id
            WHERE analysis_requests.state IN ('failed','stale','cancelled','interrupted')
                OR (analysis_requests.state='running' AND analysis_requests.expires<=?)
                OR (analysis_requests.state='queued' AND analysis_requests.requested_at<=?)""",
            (assignment_id, group_id, teacher_id, history_id, model, now, now, now - QUEUE_TTL))
        count += cursor.rowcount
    if cloud and count:
        active = conn.execute("""SELECT COUNT(*) FROM analysis_requests WHERE teacher_id=? AND model=?
            AND ((state='queued' AND requested_at>?) OR (state='running' AND expires>?))""",
                              (teacher_id, model, now - QUEUE_TTL, now)).fetchone()[0]
        if active > CLOUD_BATCH:
            raise ValueError('Одновременно можно разбирать до 5 сдач. Дождитесь завершения или отмените запрос.')
    conn.commit()
    return count


def cancel(conn, history_id, teacher_id):
    conn.execute("""UPDATE analysis_requests SET state='cancelled',token='',expires=0
        WHERE history_id=? AND teacher_id=? AND state IN ('queued','running')""", (history_id, teacher_id))
    conn.commit()


def claim(conn):
    postgres = isinstance(conn, PostgresConnection)
    if not postgres:
        conn.execute('BEGIN IMMEDIATE')
    now = int(time.time())
    conn.execute("UPDATE analysis_requests SET state='interrupted' WHERE state='queued' AND requested_at<=?",
                 (now - QUEUE_TTL,))
    # Cloud timeouts may have consumed quota. Require a deliberate retry.
    conn.execute("""UPDATE analysis_requests SET state='interrupted',token='' WHERE state='running'
        AND expires<=? AND (model=? OR attempts>=3)""", (now, analysis.CLOUD_MODEL))
    row = conn.execute("""SELECT * FROM analysis_requests WHERE state='queued' OR
        (state='running' AND expires<=?) ORDER BY id LIMIT 1""" +
        (' FOR UPDATE SKIP LOCKED' if postgres else ''), (now,)).fetchone()
    if row is None:
        conn.commit()
        return None
    job = dict(row)
    job['token'] = uuid4().hex
    conn.execute("""UPDATE analysis_requests SET state='running',token=?,expires=?,attempts=attempts+1
        WHERE id=?""", (job['token'], now + LEASE_SECONDS, job['id']))
    conn.commit()
    return job


def eligible(conn, job, snapshot):
    if not snapshot or not conn.execute("""SELECT 1 FROM analysis_requests WHERE id=? AND token=?
            AND state='running' AND expires>?""", (job['id'], job['token'], int(time.time()))).fetchone():
        return False
    if job['assignment_id']:
        return conn.execute('SELECT p.id' + ELIGIBLE + ' AND h.id=?',
                            (job['assignment_id'], job['teacher_id'], job['history_id'])).fetchone()
    if job['group_id']:
        import group_assignments as assignments
        try:
            context = assignments.classroom_context(conn, dict(role='teacher', id=job['teacher_id']),
                                                     {'group': str(job['group_id'])})
            return not context['group']['archived'] and assignments.project_in_classroom(conn, context, snapshot['project_id'])
        except (ValueError, PermissionError):
            return False
    return True


class Superseded(Exception):
    pass


def work_once(connect):
    with closing(connect()) as conn:
        job = claim(conn)
    if job is None:
        return False
    history, teacher = job['history_id'], job['teacher_id']
    state, report, project_id = 'stale', None, None
    try:
        with closing(connect()) as conn:
            snapshot = analysis.current_submission(conn, history, teacher)
            if eligible(conn, job, snapshot):
                if job['model'] != analysis.review_model():
                    raise analysis.AnalysisUnavailable('Конфигурация изменилась.')
                project_id = snapshot['project_id']
                number = snapshot['number']
                files = analysis.file_inputs(conn, history, attachment_metadata(conn, [history]).get(history, []))
                terms = analysis.assignment_terms(conn, project_id, teacher)
                titles = tuple(r['title'] for r in for_stage(conn, project_id, number))
        def before_send():
            # File extraction can take time. Recheck before any text leaves the server.
            with closing(connect()) as conn:
                if not eligible(conn, job, analysis.current_submission(conn, history, teacher)):
                    raise Superseded()

        if project_id is not None:
            report = analysis.analyze(job['model'], snapshot, files, dict(STAGES)[number], STAGE_DESCRIPTIONS[number],
                                      terms, stage_criteria=titles, before_send=before_send)
            state = 'done'
    except Superseded:
        state = 'stale'
    except analysis.AnalysisUnavailable:
        state = 'failed'
    except Exception:
        logging.error('Analysis request %s failed', job['id'])
        state = 'failed'
    with closing(connect()) as conn:
        if project_id is not None:
            begin_project_write(conn, project_id)
        if state == 'done' and not eligible(conn, job, analysis.current_submission(conn, history, teacher)):
            state = 'stale'
        updated = conn.execute("""UPDATE analysis_requests SET state=?,expires=0,token=''
            WHERE id=? AND state='running' AND token=?""", (state, job['id'], job['token']))
        if updated.rowcount and state == 'done':
            analysis.save_report(conn, history, teacher, job['model'], report)
        conn.commit()
    return True


def wake(connect):
    """Start one short-lived consumer per web process. The database owns each lease."""
    global _worker, _pending
    with _guard:
        _pending = True
        if _worker is None:
            _worker = Thread(target=_drain, args=(connect,), name='mflow-analysis', daemon=True)
            _worker.start()


def _drain(connect):
    global _worker, _pending
    while True:
        with _guard:
            _pending = False
        try:
            while work_once(connect):
                pass
        except Exception:
            logging.error('Analysis queue paused. Check database availability.')
        with _guard:
            if not _pending:
                _worker = None
                return


if __name__ == '__main__':
    import argparse
    from app import get_db
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once', action='store_true', help='Process at most one available job and exit.')
    if parser.parse_args().once:
        work_once(get_db)
    else:
        while True:
            if not work_once(get_db):
                time.sleep(2)
