"""foley's Krippendorff's α is an adapter over lacing's (lacing#115)."""

import math

import pytest

np = pytest.importorskip("numpy")
from lacing.quality import krippendorff_alpha as lacing_alpha  # noqa: E402
from lacing.testing.alpha_contract import check_alpha_adapter  # noqa: E402

from foley.eval.reliability import krippendorff_alpha  # noqa: E402


def test_foley_alpha_meets_lacings_shared_adapter_contract():
    check_alpha_adapter(
        lambda rows, level: krippendorff_alpha(
            np.array(rows, dtype=float), level=level
        ),
        levels=("nominal", "ordinal", "interval"),  # foley has no ratio level
        missing=math.nan,
    )


def test_foley_edge_conventions_are_pinned():
    # default level is ordinal (ek defaults to nominal)
    data = np.array([[1, 2, 3, 3], [1, 3, 3, 1]], dtype=float)
    assert krippendorff_alpha(data) == pytest.approx(
        lacing_alpha(data.tolist(), distance="ordinal")
    )
    assert krippendorff_alpha(data) != pytest.approx(
        krippendorff_alpha(data, level="nominal")
    )
    # no unit with two ratings -> 1.0 where lacing raises
    lonely = np.array([[1, np.nan], [np.nan, 2]])
    assert krippendorff_alpha(lonely) == 1.0
    with pytest.raises(ValueError):
        lacing_alpha(lonely.tolist())
    assert krippendorff_alpha(np.array([[1.0, 2.0, 3.0]])) == 1.0  # one rater
    # one distinct value: nothing to disagree about
    assert krippendorff_alpha(np.array([[2.0, 2.0], [2.0, 2.0]])) == 1.0


def test_value_domain_refuses_a_rating_outside_it_and_ignores_an_unseen_label():
    data = np.array([[0, 1, 2, 3], [0, 1, 2, 2]], dtype=float)
    assert krippendorff_alpha(data, value_domain=[0, 1, 2, 3, 4]) == pytest.approx(
        krippendorff_alpha(data)
    )
    with pytest.raises(ValueError, match="outside value_domain"):
        krippendorff_alpha(data, value_domain=[0, 1, 2])


def test_an_unknown_level_is_refused():
    with pytest.raises(ValueError, match="unknown level"):
        krippendorff_alpha(np.array([[1.0, 2.0], [1.0, 2.0]]), level="ratio")


def test_a_dataframe_and_none_are_read_as_a_2d_array_like():
    """The docstring's '2-D array-like' includes a DataFrame with named columns."""
    pd = pytest.importorskip("pandas")
    from foley.eval.reliability import krippendorff_alpha

    rows = [[1, 2, 3, 3, 2], [1, 2, 3, 3, None]]
    want = krippendorff_alpha([[1, 2, 3, 3, 2], [1, 2, 3, 3, float("nan")]])
    frame = pd.DataFrame(rows, columns=list("uvwxy"))
    assert krippendorff_alpha(frame) == want
    assert krippendorff_alpha(rows) == want


def test_a_ragged_or_1d_input_is_a_value_error():
    from foley.eval.reliability import krippendorff_alpha

    with pytest.raises(ValueError):
        krippendorff_alpha([[1, 2], [1]])
    with pytest.raises(ValueError):
        krippendorff_alpha([1, 2, 3])


def test_a_masked_cell_is_missing():
    import numpy as np

    from foley.eval.reliability import krippendorff_alpha

    masked = np.ma.array([[1, 2, 3], [1, 2, 4]], mask=[[0, 0, 1], [0, 0, 0]])
    assert krippendorff_alpha(masked) == krippendorff_alpha([[1, 2, None], [1, 2, 4]])
