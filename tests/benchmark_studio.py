"""Measure editor markup and single-card updates on a disposable team project."""
from datetime import timedelta
import json
from statistics import median
import time

from benchmark_queries import TeacherCabinetTests


def measure(request, expected=200):
    durations = []
    for _ in range(10):
        start = time.perf_counter()
        response = request()
        durations.append((time.perf_counter() - start) * 1000)
        assert response.status_code == expected, response.status_code
    return dict(median_ms=round(median(durations[1:]), 2), bytes=len(response.data))


def main():
    TeacherCabinetTests.setUpClass()
    try:
        case = TeacherCabinetTests()
        case.setUp()
        conn = case.module.get_db()
        today = case.module.business_today()
        conn.executemany("""INSERT INTO tasks(project_id,title,status,assignee_id,deadline,stage_number,description)
                            VALUES(2,?,?,3,?,?,?)""",
            [(f'Сверить замеры в кабинете {n}', ('todo', 'progress', 'done')[n % 3],
              (today + timedelta(days=n % 20 - 3)).isoformat() if n % 7 else '',
              n % 5 + 1, 'Описание ' * 190) for n in range(600)])
        conn.commit()
        conn.close()
        case.sign_in(3)
        results = {'editor': measure(lambda: case.client.get('/next/project/2'))}
        state = 'done'

        def move():
            nonlocal state
            old, state = state, 'progress' if state == 'done' else 'done'
            return case.post('/project/2/status', json=dict(task_id=3, status=state, expected=old, response='task'))

        results['move'] = measure(move)
        if 'studio_task_index' in case.module.app.view_functions:
            results['index'] = measure(lambda: case.client.get('/next/project/2/task-index'))
        print(json.dumps(results, indent=2))
    finally:
        TeacherCabinetTests.tearDownClass()


if __name__ == '__main__':
    main()
