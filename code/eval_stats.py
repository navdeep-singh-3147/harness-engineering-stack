"""eval_stats.py - compare two harness configurations honestly. Run: python eval_stats.py
Uses a task-level bootstrap so repeated trials of the same task are not treated as independent."""
import math, random

def two_proportion_ci(pass_a, n_a, pass_b, n_b, z=1.96):
    pa, pb = pass_a / n_a, pass_b / n_b
    se = math.sqrt(pa * (1 - pa) / n_a + pb * (1 - pb) / n_b)
    d = pb - pa
    return d, d - z * se, d + z * se

def bootstrap_by_task(results_a, results_b, iters=5_000, seed=0):
    """results_x: {task_id: [1, 0, 1, ...] trials}. Resample TASKS, not runs."""
    rng, tasks = random.Random(seed), sorted(results_a)
    diffs = []
    for _ in range(iters):
        sample = [rng.choice(tasks) for _ in tasks]
        a = sum(sum(results_a[t]) / len(results_a[t]) for t in sample) / len(sample)
        b = sum(sum(results_b[t]) / len(results_b[t]) for t in sample) / len(sample)
        diffs.append(b - a)
    diffs.sort()
    return diffs[int(0.025 * iters)], diffs[int(0.975 * iters)]

if __name__ == "__main__":
    for n, a, b in [(100, 58, 66), (400, 232, 264)]:
        d, lo, hi = two_proportion_ci(a, n, b, n)
        print(f"n={n:<4} B-A = {d:+.1%}  95% CI [{lo:+.1%}, {hi:+.1%}]  {'significant' if lo > 0 or hi < 0 else 'not significant'}")
    rng = random.Random(1)
    difficulty = {f"task{i}": rng.random() for i in range(40)}        # some tasks are just hard
    A = {t: [int(rng.random() < 0.9 - p * 0.7) for _ in range(5)] for t, p in difficulty.items()}
    B = {t: [int(rng.random() < 0.95 - p * 0.7) for _ in range(5)] for t, p in difficulty.items()}
    lo, hi = bootstrap_by_task(A, B)
    pa = sum(map(sum, A.values())) / 200; pb = sum(map(sum, B.values())) / 200
    print(f"40 tasks x 5 trials: A {pa:.1%}, B {pb:.1%}, task-bootstrap 95% CI for B-A [{lo:+.1%}, {hi:+.1%}]")
