"""Train the pose MLP on HaGRID v2 landmarks (hagrid/hands.npz).
Run with numpy + scikit-learn; writes models/pose_mlp.npz.
HaGRID images have mixed orientations and no size in the annotations, so x is
stretched by a random aspect factor during training: the model learns to ignore it."""
import sys, time
from pathlib import Path
import numpy as np
from sklearn.neural_network import MLPClassifier

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from gesturescroll.posemodel import features  # noqa: E402

rng = np.random.default_rng(0)
d = np.load(r"hagrid/hands.npz")
lm, y, split, classes = d["lm"], d["y"], d["split"], d["classes"]


def augment(pts):
    p = pts.copy()
    p[:, 0] *= np.exp(rng.uniform(np.log(9 / 16), np.log(16 / 9)))
    a = rng.normal(0, np.radians(12))
    c, s = np.cos(a), np.sin(a)
    p = (p - p[0]) @ np.array([[c, -s], [s, c]]).T
    if rng.random() < 0.5:
        p[:, 0] = -p[:, 0]
    return p + rng.normal(0, 0.004, p.shape) * np.ptp(p, axis=0).max()


def build(idx, aug, copies=1):
    X, Y = [], []
    for _ in range(copies):
        for i in idx:
            f = features(augment(lm[i]) if aug else lm[i] * [16 / 9, 1])
            if f is not None:
                X.append(f); Y.append(y[i])
    return np.array(X, np.float32), np.array(Y)


t0 = time.time()
tr = np.where(split == 0)[0]
te = np.where(split == 2)[0]
Xtr, Ytr = build(tr, True)
Xte, Yte = build(te, True)
print(f"dati pronti: {len(Xtr)} allenamento, {len(Xte)} test ({(time.time()-t0)/60:.1f} min)", flush=True)
mean, std = Xtr.mean(0), Xtr.std(0) + 1e-6
clf = MLPClassifier(hidden_layer_sizes=(128, 64), batch_size=1024, max_iter=25, early_stopping=True,
                    n_iter_no_change=3, random_state=0, verbose=False)
clf.fit((Xtr - mean) / std, Ytr)
acc = (clf.predict((Xte - mean) / std) == Yte).mean()
print(f"allenato in {(time.time()-t0)/60:.1f} min, epoche {clf.n_iter_}; accuratezza sul test: {acc:.3f}", flush=True)
pred = clf.predict((Xte - mean) / std)
for i, c in enumerate(classes):
    m = Yte == i
    print(f"  {c:16} {(pred[m] == i).mean():.3f}")
out = {"classes": classes, "mean": mean, "std": std, "n_layers": len(clf.coefs_)}
for i, (W, b) in enumerate(zip(clf.coefs_, clf.intercepts_)):
    out[f"W{i}"], out[f"b{i}"] = W.astype(np.float32), b.astype(np.float32)
np.savez_compressed(ROOT / "models" / "pose_mlp.npz", **out)
np.savez_compressed(r"hagrid/test_eval.npz", pred=pred, y=Yte)
print("salvato models/pose_mlp.npz", flush=True)
