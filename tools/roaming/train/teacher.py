"""Разметка допустимых целочисленных позиций танка на фиксированной арене."""

from collections import deque

import numpy as np


# Индексы действий из TankEnvironment.
VECTORS = ((-1, 0), (1, 0), (0, -1), (0, 1))


def free_positions(profile, size):
    height, width = profile["Height"], profile["Width"]
    y, x = np.mgrid[:height - size + 1, :width - size + 1]
    free = np.ones(y.shape, dtype=bool)
    for wall in profile["Walls"]:
        overlap_x = (x < wall["X"] + wall["Width"]) & (x + size > wall["X"])
        overlap_y = (y < wall["Y"] + wall["Height"]) & (y + size > wall["Y"])
        free &= ~(overlap_x & overlap_y)
    return free


def fully_open_cells(free, stride):
    """В ячейке должны помещаться все возможные смещения старта по X и Y."""
    height, width = free.shape
    rows = (height + stride - 1) // stride
    cols = (width + stride - 1) // stride
    padded = np.ones((rows * stride, cols * stride), dtype=bool)
    padded[:height, :width] = free
    return padded.reshape(rows, stride, cols, stride).all(axis=(1, 3))


def patrol_cycle(full):
    """Сшиваем обходы квадратов 2×2 в один цикл через интересующие области."""
    rows, cols = full.shape
    squares = {}
    for y in range(0, rows - 1, 2):
        for x in range(0, cols - 1, 2):
            if full[y:y+2, x:x+2].all():
                a, b = (y, x), (y, x+1)
                c, d = (y+1, x+1), (y+1, x)
                squares[a] = {a: b, b: c, c: d, d: a}

    root = next(iter(squares))
    queue = deque([root])
    seen = {root}
    edges = []
    while queue:
        y, x = queue.popleft()
        for action in (1, 0, 3, 2):
            dx, dy = VECTORS[action]
            neighbor = ny, nx = y + 2 * dy, x + 2 * dx
            if neighbor in seen or neighbor not in squares:
                continue
            if not full[min(y, ny):max(y, ny)+2, min(x, nx):max(x, nx)+2].all():
                continue
            seen.add(neighbor)
            queue.append(neighbor)
            edges.append(((y, x), neighbor, action))

    # Расстояние между ориентирами 110 px оставляет место для поворотов корпуса 96×96.
    keep = {root}
    for y in range(0, rows + 11, 11):
        for x in range(0, cols + 11, 11):
            keep.add(min(seen, key=lambda p: (abs(p[0] - y) + abs(p[1] - x), p)))
    for parent, child, _ in reversed(edges):
        if child in keep:
            keep.add(parent)

    route = squares[root].copy()
    for (y, x), child, action in edges:
        if child not in keep:
            continue
        ny, nx = child
        route.update(squares[child])
        # Два встречных ребра соседних обходов заменяются двумя переходами между ними.
        entrances = (
            ((y+1, x), (ny, nx+1)),
            ((y, x+1), (ny+1, nx)),
            ((y, x), (ny+1, nx+1)),
            ((y+1, x+1), (ny, nx)),
        )
        left, right = entrances[action]
        route[left], route[right] = route[right], route[left]

    labels = np.full(full.shape, -1, dtype=np.int8)
    current = next(iter(route))
    for _ in route:
        if labels[current] != -1:
            raise ValueError("Вместо одного замкнутого маршрута получились короткие циклы.")
        successor = route[current]
        vector = successor[1] - current[1], successor[0] - current[0]
        labels[current] = VECTORS.index(vector)
        current = successor
    return labels


def connect_cells(cycle, full):
    """Прокладываем кратчайшее присоединение к циклу для целиком свободных ячеек."""
    rows, cols = full.shape
    distance = np.where(cycle >= 0, 0, -1)
    queue = deque(zip(*np.where(cycle >= 0)))
    while queue:
        y, x = queue.popleft()
        for dx, dy in VECTORS:
            ny, nx = y - dy, x - dx
            if 0 <= ny < rows and 0 <= nx < cols and full[ny, nx] and distance[ny, nx] < 0:
                distance[ny, nx] = distance[y, x] + 1
                queue.append((ny, nx))
    actions = cycle.copy()
    for y, x in zip(*np.where(distance > 0)):
        for action in (1, 0, 3, 2):
            dx, dy = VECTORS[action]
            ny, nx = y + dy, x + dx
            if 0 <= ny < rows and 0 <= nx < cols and distance[ny, nx] == distance[y, x] - 1:
                actions[y, x] = action
                break
    return actions


def label_pixels(actions, free, stride):
    """Разрешаем неполные ячейки у стен отдельно для каждого смещения внутри ячейки."""
    height, width = free.shape
    labels = actions.repeat(stride, 0).repeat(stride, 1)[:height, :width]
    labels[~free] = -1
    while True:
        valid = labels >= 0
        pending = free & ~valid
        if not pending.any():
            return labels
        for action, (dx, dy) in enumerate(VECTORS):
            sx, sy = stride * dx, stride * dy
            neighbors = np.roll(valid, (-sy, -sx), axis=(0, 1)) & pending
            if sy > 0:
                neighbors[-sy:] = False
            elif sy < 0:
                neighbors[:-sy] = False
            if sx > 0:
                neighbors[:, -sx:] = False
            elif sx < 0:
                neighbors[:, :-sx] = False
            labels[neighbors] = action
            pending[neighbors] = False
        if np.array_equal(valid, labels >= 0):
            raise ValueError("Обнаружена область, из которой нельзя попасть на маршрут.")


def make_examples(profile):
    stride = profile["MoveSpeed"]
    free = free_positions(profile, profile["TankSize"])
    full = fully_open_cells(free, stride)
    cycle = patrol_cycle(full)
    labels = label_pixels(connect_cells(cycle, full), free, stride)
    ys, xs = np.where(free)
    return np.column_stack((xs, ys)), labels[ys, xs], int(np.count_nonzero(cycle >= 0))
