"""Fit the approved display ramp with Blender's bundled stock OCIO, offline."""
import itertools
import json
from pathlib import Path
import sys

import numpy as np
import PyOpenColorIO as ocio


def evaluate(processor, samples):
    pixels = np.ascontiguousarray(samples, dtype=np.float32).copy()
    processor.applyRGB(pixels.reshape(-1, 3))
    return pixels


def solve(config, targets):
    """Solve in log FilmLight E-Gamut, the input domain of the stock AgX display LUT."""
    space = "Linear FilmLight E-Gamut"
    display = config.getProcessor(space, "sRGB", "AgX", ocio.TRANSFORM_DIR_FORWARD).getDefaultCPUProcessor()
    linear = config.getProcessor(space, "Linear Rec.709").getDefaultCPUProcessor()

    def output(logs):
        return evaluate(display, np.exp2(logs)) * 255

    axis = np.arange(-12.4, 4.6, .5)
    grid = np.asarray(list(itertools.product(axis, repeat=3)), dtype=np.float32)
    chart = output(grid)
    start = []
    for point in targets:
        err = np.sum((chart - point) ** 2, axis=-1)
        start.append(grid[np.argmin(err)])
    inverse = config.getProcessor(space, "sRGB", "AgX", ocio.TRANSFORM_DIR_INVERSE).getDefaultCPUProcessor()
    inverse_seed = np.log2(np.clip(evaluate(inverse, targets / 255), 2**-12.4, 32))
    current = np.stack([start, inverse_seed], axis=1).reshape(-1, 3)
    goals = np.repeat(targets, 2, axis=0)
    directions = np.asarray(list(itertools.product((0, -1, 1), repeat=3)))
    rows = np.arange(len(goals))
    for step in (.25, .125, .0625, .03125, .015625, .0078125, .00390625, .001953125):
        for _ in range(12):
            candidates = np.clip(current[:, None] + step * directions, -12.4, 5)
            err = np.sum((output(candidates) - goals[:, None]) ** 2, axis=-1)
            best = err.argmin(axis=1)
            current = candidates[rows, best]
            if not best.any():
                break
    # Fit neighbouring knots jointly. Distinct LUT inputs can share the same
    # display RGB yet interpolate through very different colours between knots.
    results = []
    for seeds, target in zip(current.reshape(-1, 25, 2, 3), targets.reshape(-1, 25, 3)):
        # Choose a continuous path through both the inverse-LUT and forward-search
        # candidates. Saturated targets may have several disconnected near-solutions.
        cost = np.zeros(2)
        parents = []
        for i in range(1, len(target)):
            w = np.linspace(0, 1, 9)[None, None, :, None]
            prior = seeds[i-1, :, None, None, :]
            following = seeds[i, None, :, None, :]
            rgb = evaluate(display, (1-w)*np.exp2(prior) + w*np.exp2(following)) * 255
            desired = (1-w)*target[i-1] + w*target[i]
            pair_cost = ((rgb - desired)**2).sum(axis=(-1, -2))
            pair_cost += .03 * ((following-prior)**2).sum(axis=(-1, -2))
            transitions = cost[:, None] + pair_cost
            parents.append(transitions.argmin(axis=0))
            cost = transitions.min(axis=0)
        choice = [int(cost.argmin())]
        for previous in reversed(parents):
            choice.append(previous[choice[-1]])
        path = seeds[np.arange(len(target)), choice[::-1]]
        steps = np.linspace(0, 24, 193)
        left = np.minimum(steps.astype(int), 23)
        weight = (steps - left)[:, None]
        desired = target[left] * (1 - weight) + target[left + 1] * weight

        def residual(logs):
            e = np.exp2(logs)
            samples = e[..., left, :] * (1 - weight) + e[..., left + 1, :] * weight
            delta = evaluate(display, samples) * 255 - desired
            # Adjacent-display error differences penalize false ridges and hue reversals.
            terms = (delta, 1.6 * (delta[..., 5:, :] - delta[..., :-5, :]),
                     1.5 * np.diff(logs, n=2, axis=-2), .12 * np.diff(logs, axis=-2))
            return np.concatenate([t.reshape(*logs.shape[:-2], -1) for t in terms], axis=-1)

        damping = 16
        offsets = .0008 * np.eye(path.size).reshape(-1, *path.shape)
        for _ in range(100):
            base = residual(path)
            jacobian = (residual(path + offsets) - base) / .0008
            normal = jacobian @ jacobian.T + damping * np.eye(path.size)
            change = np.linalg.solve(normal, -jacobian @ base).reshape(path.shape)
            trial = np.clip(path + np.clip(change, -.55, .55), -12.4, 5)
            after = residual(trial)
            if after @ after < base @ base:
                path = trial
                damping = max(.3, damping * .55)
            else:
                damping *= 3
                if damping > 1e7:
                    break
        results.append(evaluate(linear, np.exp2(path)))
    return np.concatenate(results)


def main():
    config, profiles, destination = sys.argv[-3:]
    config = ocio.Config.CreateFromFile(config)
    profiles = json.loads(Path(profiles).read_text())
    # A native Blender Color Ramp supports 32 elements. Use 25 uniformly spaced knots.
    ts = np.linspace(0, 1, 25)
    targets = []
    for look in profiles["looks"]:
        colors = np.array([[int(h[i:i+2], 16) for i in (0, 2, 4)] for h in look["samples"]])
        targets.extend(np.stack([np.interp(ts, (0, .5, 1), channel) for channel in colors.T], axis=1))
    fitted = solve(config, np.asarray(targets)).reshape(-1, len(ts), 3)
    curves = {look["key"]: np.round(path.astype(float), 8).tolist()
              for look, path in zip(profiles["looks"], fitted)}
    Path(destination).write_text(json.dumps(curves, indent=2) + "\n")


if __name__ == "__main__":
    main()
