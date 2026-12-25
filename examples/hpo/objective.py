"""Tuning example: gradient boosting on scikit-learn's handwritten digits (1,797 real images).

IdleGrid calls objective() once per trial, each time with other parameters, on whichever laptop is idle.
"""

from sklearn.datasets import load_digits
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import cross_val_score


def objective(params: dict) -> float:
    """Mean accuracy over 3 folds; higher is better."""
    X, y = load_digits(return_X_y=True)
    model = HistGradientBoostingClassifier(random_state=42, early_stopping=False, **params)
    scores = cross_val_score(model, X, y, cv=3)
    print(f"fold accuracies: {scores}")
    return scores.mean()
