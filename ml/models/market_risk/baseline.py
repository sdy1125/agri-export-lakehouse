"""Transparent business-rule benchmark; the score is not a probability."""


def baseline_score(frame, high_cv):
    """Fixed equal thirds with a train-feature median for volatility."""
    return ((frame.partner_rank.le(5).astype(float)
             + frame.share_change_1y.lt(0).astype(float)
             + frame.share_cv_3y.gt(high_cv).astype(float)) / 3).to_numpy()
