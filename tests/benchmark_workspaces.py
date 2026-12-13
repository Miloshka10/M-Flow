"""Repeatable local comparison on disposable SQLite fixtures, no network or credentials."""
from datetime import timedelta
import json
from statistics import median
import time
from benchmark_queries import TeacherCabinetTests, measure


def benchmark(case, path):
    # Warm up Python imports, templates and SQLite before timing. SQL tracing
    # noticeably distorts timings, so count statements in a separate pass.
    summary = measure(case, path)
    lengths, durations = [], []
    for _ in range(9):
        start = time.perf_counter()
        response = case.client.get(path)
        durations.append((time.perf_counter() - start) * 1000)
        assert response.status_code == 200
        lengths.append(len(response.data))
    summary.update(median_ms=round(median(durations), 2), bytes=int(median(lengths)))
    return summary


def main():
    TeacherCabinetTests.setUpClass()
    try:
        case = TeacherCabinetTests()
        case.setUp()
        conn = case.module.get_db()
        today = case.module.business_today()
        for pid in range(10, 210):
            conn.execute('INSERT INTO projects(id,name,owner_id) VALUES(?,?,3)', (pid, f'Проект {pid}'))
            conn.executemany('INSERT INTO project_members VALUES(?,?)', [(pid, 1), (pid, 3)])
            conn.executemany('''INSERT INTO tasks(project_id,title,status,assignee_id,deadline,stage_number)
                               VALUES(?,?,?,3,?,1)''',
                [(pid, f'Задача {n}', ('todo', 'progress', 'done')[n % 3],
                  (today + timedelta(days=n - 3)).isoformat() if n % 7 else '') for n in range(20)])
        conn.commit()
        conn.close()
        results = {}
        for uid, paths in ((1, ('/teacher', '/teacher/review')), (3, ('/', '/plan', '/next'))):
            case.sign_in(uid)
            for path in paths:
                results[path] = benchmark(case, path)
        print(json.dumps(results, ensure_ascii=False, indent=2))
    finally:
        TeacherCabinetTests.tearDownClass()


if __name__ == '__main__':
    main()
