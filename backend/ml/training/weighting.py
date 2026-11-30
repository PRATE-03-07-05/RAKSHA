"""Capped training-only loss weights and a He-normal ReLU initializer."""
import numpy as np
from sklearn.neural_network import MLPClassifier


def class_loss_weights(y, power=.5, cap=4., urgent_multiplier=1.):
    """Mean row weight 1, bounded above by cap; no resampling/validation counts.

    Raw class preference is (N / (K * count))**power, optionally multiplied for
    native levels 1/2. Bisection normalizes while respecting the cap exactly.
    """
    y = np.asarray(y)
    if y.size == 0 or not 0 <= power <= 1 or not np.isfinite(cap) or cap < 1:
        raise ValueError("Invalid class-weight power/cap or empty labels")
    if not np.isfinite(urgent_multiplier) or urgent_multiplier < 1:
        raise ValueError("Urgent multiplier must be finite and >=1")
    classes, inverse, counts = np.unique(y, return_inverse=True, return_counts=True)
    raw = (len(y) / (len(classes) * counts)) ** power
    raw *= np.array([urgent_multiplier if str(c) in {"1", "2"} else 1. for c in classes])
    low, high = 0., cap / raw.min()
    for _ in range(60):
        scale = (low + high) / 2
        mean = np.sum(counts * np.minimum(cap, raw * scale)) / len(y)
        if mean < 1:
            low = scale
        else:
            high = scale
    weights = np.minimum(cap, raw * ((low + high) / 2))
    return weights[inverse], {str(c): float(w) for c, w in zip(classes, weights)}


class HeInitializedMLPClassifier(MLPClassifier):
    """Experimental sklearn 1.8 initializer hook; serving artifacts pin version."""
    def _init_coef(self, fan_in, fan_out, dtype):
        if self.activation != "relu":
            raise ValueError("He-normal initialization is used only with ReLU")
        if len(getattr(self, "coefs_", [])) == self.n_layers_ - 2:
            # The final layer is softmax, not ReLU; preserve Glorot there.
            return super()._init_coef(fan_in, fan_out, dtype)
        weights = self._random_state.normal(0., np.sqrt(2. / fan_in), size=(fan_in, fan_out))
        return weights.astype(dtype, copy=False), np.zeros(fan_out, dtype=dtype)
