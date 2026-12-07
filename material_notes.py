"""Teacher feedback anchored to immutable material versions."""
from database import execute_schema, insert_id
from notifications import notify_project


def initialize(conn):
    execute_schema(conn, """CREATE TABLE IF NOT EXISTS material_notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        attachment_id INTEGER NOT NULL REFERENCES submission_attachments(id),
        teacher_id INTEGER NOT NULL REFERENCES users(id),
        page INTEGER NOT NULL CHECK(page > 0),
        x INTEGER, y INTEGER,
        location TEXT NOT NULL, message TEXT NOT NULL, form_key TEXT NOT NULL UNIQUE,
        resolved_file INTEGER REFERENCES submission_attachments(id),
        resolved_by INTEGER REFERENCES users(id),
        CHECK ((x IS NULL AND y IS NULL) OR
               (x IS NOT NULL AND y IS NOT NULL AND x BETWEEN 0 AND 100 AND y BETWEEN 0 AND 100))
    )""")
    conn.execute('CREATE INDEX IF NOT EXISTS idx_material_notes_file ON material_notes(attachment_id)')


def stage_notes(conn, pid, file):
    return conn.execute("""SELECT n.*, a.filename, h.attempt, u.username FROM material_notes n
        JOIN submission_attachments a ON a.id=n.attachment_id JOIN work_history h ON h.id=a.history_id
        JOIN users u ON u.id=n.teacher_id WHERE h.project_id=? AND h.kind='stage' AND h.number=?
        AND (h.id<? OR a.id=?) ORDER BY h.id DESC,n.id""",
        (pid, file['number'], file['history_id'], file['id'])).fetchall()


def open_stage_notes(conn, pid, number, submission_id):
    return conn.execute("""SELECT n.id,n.attachment_id,n.page,n.message,a.filename,h.attempt
            FROM work_history h JOIN submission_attachments a ON a.history_id=h.id
            JOIN material_notes n ON n.attachment_id=a.id
            WHERE h.project_id=? AND h.kind='stage' AND h.number=? AND h.id<=? AND n.resolved_file IS NULL
            ORDER BY h.id DESC,n.id DESC""", (pid, number, submission_id)).fetchall()


def link(pid, attachment, page, note):
    return f'/project/{pid}/attachments/{attachment}/preview?page={page}#note-{note}'


def add(conn, pid, file, teacher, page, visual, key, form):
    existing = conn.execute('SELECT id FROM material_notes WHERE form_key=?', (key,)).fetchone()
    if existing:
        return link(pid, file['id'], page, existing['id'])
    message = form.get('message', '').strip()
    location = form.get('location', '').strip()
    if not 1 <= len(message) <= 1200 or len(location) > 160:
        raise ValueError('Введите замечание до 1200 символов. Описание места — до 160 символов.')
    x, y = form.get('x', ''), form.get('y', '')
    if x or y:
        if not visual or not all(v.isascii() and v.isdigit() and len(v) <= 3 and int(v) <= 100 for v in (x, y)):
            raise ValueError('Отметьте точку на странице ещё раз.')
        x, y = int(x), int(y)
    else:
        x = y = None
    note = insert_id(conn, """INSERT INTO material_notes(attachment_id,teacher_id,page,x,y,location,message,form_key)
        VALUES(?,?,?,?,?,?,?,?)""", (file['id'], teacher, page, x, y, location, message, key))
    target = link(pid, file['id'], page, note)
    student_target = target.replace('#note-', '#pin-') if x is not None else target
    notify_project(conn, pid, 'student', f'stage:material:{note}', 'Замечание к файлу', message, student_target)
    return target


def resolve(conn, pid, file, teacher, note_id):
    note = conn.execute("""SELECT n.id,n.resolved_file FROM material_notes n
        JOIN submission_attachments a ON a.id=n.attachment_id JOIN work_history h ON h.id=a.history_id
        WHERE n.id=? AND h.project_id=? AND h.kind='stage' AND h.number=? AND h.id<?""",
        (note_id, pid, file['number'], file['history_id'])).fetchone()
    if not note:
        raise ValueError('Откройте замечание из следующей сдачи этого этапа.')
    if note['resolved_file'] is None:
        conn.execute('UPDATE material_notes SET resolved_file=?,resolved_by=? WHERE id=?', (file['id'], teacher, note_id))
        notify_project(conn, pid, 'student', f'stage:material:resolved:{note_id}', 'Учитель подтвердил исправление',
                       file['filename'], link(pid, file['id'], 1, note_id))
