"""Обучение нейросети патруля по примерам движения на карте с семью стенами."""

import argparse
import json
import struct
from pathlib import Path

import numpy as np
from sklearn.tree import DecisionTreeClassifier

from teacher import make_examples


PROFILE = Path(__file__).resolve().parents[3] / "docs/profiles/lidar-hard.json"
ADAM_STEPS = 240
BATCH_SIZE = 1024


def fit_partition(coords, actions, rng, seed):
    # Запрашиваем у учителя примеры из тех областей, где дерево ещё допускает ошибки.
    selected = np.sort(rng.choice(len(coords), size=75000, replace=False))
    for _ in range(12):
        tree = DecisionTreeClassifier(random_state=seed).fit(coords[selected], actions[selected])
        errors = np.flatnonzero(tree.predict(coords) != actions)
        if len(errors) == 0:
            return tree, selected
        selected = np.union1d(selected, errors)
    raise RuntimeError("Не достигнуто совпадение разметки на всех допустимых позициях.")


def rectangles(tree):
    regions = {}

    def visit(node, bounds):
        if tree.children_left[node] < 0:
            regions[node] = bounds
            return
        axis = tree.feature[node]
        border = int(tree.threshold[node])
        lower, upper = bounds.copy(), bounds.copy()
        lower[2 * axis + 1] = border
        upper[2 * axis] = border + 1
        visit(tree.children_left[node], lower)
        visit(tree.children_right[node], upper)

    visit(0, [None] * 4)
    return regions


def relu_features(classifier, profile):
    # Представляем области дерева двумя слоями стандартного MLP. Первый измеряет
    # выход за каждую границу, второй активирует область, когда все четыре условия выполнены.
    tree = classifier.tree_
    regions = rectangles(tree)
    classes = {node: int(np.argmax(tree.value[node, 0])) for node in regions}
    default_class = np.bincount(list(classes.values())).argmax()
    active = [node for node in regions if classes[node] != default_class]
    cuts = sorted({(side, border) for node in active for side, border in enumerate(regions[node])
                   if border is not None})
    if not (4 <= len(active) <= 512 and 4 <= len(cuts) <= 512):
        raise ValueError("Выбранная ширина слоя не поддерживается QNetwork.")

    first_weights = np.zeros((len(cuts), 40), dtype=np.float32)
    first_bias = np.zeros(len(cuts), dtype=np.float32)
    for k, (side, border) in enumerate(cuts):
        axis = side // 2
        sign = 1 if side % 2 else -1
        dimension = (profile["Width"], profile["Height"])[axis]
        first_weights[k, 38 + axis] = sign * 2 * dimension
        first_bias[k] = -sign * 2 * (profile["TankSize"] / 2 + border + sign * 0.25)

    second_weights = np.zeros((len(active), len(cuts)), dtype=np.float32)
    for row, node in enumerate(active):
        for side, border in enumerate(regions[node]):
            if border is not None:
                second_weights[row, cuts.index((side, border))] = -1
    second_bias = np.ones(len(active), dtype=np.float32)
    feature_index = np.full(tree.node_count, len(active), dtype=int)
    for i, node in enumerate(active):
        feature_index[node] = i
    return [(first_weights, first_bias), (second_weights, second_bias)], feature_index


def train_action_layer(feature, target, rng):
    # На пиксельной сетке возможна максимум одна единичная активация, поэтому
    # прямой проход и градиент последнего слоя можно вычислить по индексу признака.
    count = feature.max()
    samples = [np.flatnonzero(feature == group) for group in range(count + 1)]
    weights = np.zeros((count + 1, 4))
    weights[:count] = rng.normal(0, 0.05, (count, 4))
    moment = np.zeros_like(weights)
    variance = np.zeros_like(weights)
    measured_loss = []
    for iteration in range(1, ADAM_STEPS + 1):
        groups = rng.integers(count, size=BATCH_SIZE)
        groups[:BATCH_SIZE // 6] = count
        selected = [samples[g][rng.integers(len(samples[g]))] for g in groups]
        labels = target[selected]
        groups = feature[selected]
        logits = weights[count] + np.where((groups < count)[:, None], weights[groups], 0)
        probabilities = np.exp(logits - logits.max(axis=1, keepdims=True))
        probabilities /= probabilities.sum(axis=1, keepdims=True)
        if iteration in (1, ADAM_STEPS):
            measured_loss.append(float(-np.log(probabilities[np.arange(BATCH_SIZE), labels]).mean()))
        probabilities[np.arange(BATCH_SIZE), labels] -= 1
        probabilities /= BATCH_SIZE
        gradient = np.zeros_like(weights)
        active = groups < count
        np.add.at(gradient, groups[active], probabilities[active])
        gradient[count] = probabilities.sum(axis=0)
        moment = 0.9 * moment + 0.1 * gradient
        variance = 0.999 * variance + 0.001 * gradient ** 2
        weights -= 0.035 * (moment / (1 - 0.9 ** iteration)) / (np.sqrt(variance / (1 - 0.999 ** iteration)) + 1e-8)
    predictions = (weights[count] + np.where((feature < count)[:, None], weights[feature], 0)).argmax(axis=1)
    if not np.array_equal(predictions, target):
        raise RuntimeError("Выходной слой ошибается на обучающих примерах.")
    return (weights[:count].T, weights[count]), measured_loss


def train(seed, output):
    profile = json.loads(PROFILE.read_text(encoding="utf-8-sig"))
    if (profile["Sensor"], profile["LidarLevel"], profile["LidarMirrored"],
            profile["MoveSpeed"], profile["TankSize"]) != (2, 4, True, 10, 96):
        raise ValueError("Тренер рассчитан на исходный профиль с 16 лучами и шагом движения 10.")
    coords, actions, cycle_length = make_examples(profile)
    rng = np.random.default_rng(seed)
    classifier, selected = fit_partition(coords, actions, rng, seed)
    layers, feature_index = relu_features(classifier, profile)
    feature = feature_index[classifier.apply(coords[selected])]
    output_layer, loss = train_action_layer(feature, actions[selected], rng)
    layers.append(output_layer)
    widths = [40] + [len(bias) for weights, bias in layers]

    output.mkdir(parents=True, exist_ok=True)
    with (output / "weights.bin").open("wb") as stream:
        for weights, bias in layers:
            values = np.concatenate((weights.ravel(), bias)).astype("<f4")
            stream.write(struct.pack("<i", len(values)))
            stream.write(values.tobytes())
    profile.update(
        Name="Патруль · семь стен",
        Notes="Обучение с учителем на фиксированной карте. Сеть ReLU выбирает направление по координатам центра танка. Примеры получены из обхода карты и путей присоединения к нему. Остальные входы лидара имеют нулевые веса. Сводка обучения сохранена в событиях запуска.",
        LidarPosition=True, HiddenLayers=widths[1:-1], Activation=0, Dueling=False, Noisy=False,
        Seed=seed, EnvironmentCount=1, Policy=1, ReplayCapacity=2000, EvaluationEpisodes=30,
    )
    report = dict(seed=seed, uniqueTrainingExamples=len(selected), checkedStartingPositions=len(coords),
                  supervisedAdamUpdates=ADAM_STEPS, miniBatchSize=BATCH_SIZE, cycleLength=cycle_length,
                  widths=widths, supervisedExamplesProcessed=ADAM_STEPS * BATCH_SIZE,
                  firstBatchCrossEntropy=loss[0], finalBatchCrossEntropy=loss[-1])
    for name, document in (("profile.json", profile), ("training.json", report)):
        (output / name).write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=int)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    train(args.seed, args.output)
