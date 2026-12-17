"""Tests for bn_modeller.widgets.plots.correlation_heatmap_view."""

import numpy as np
import pandas as pd
import pingouin
import pytest
from PySide6.QtCore import QCoreApplication, QSettings, Qt
from PySide6.QtSql import QSqlDatabase
from scipy import stats

from bn_modeller.models import (
    CorrelationSQLProxyModel,
    DependencyManyToManySqlTableModel,
    FilterPairTableSQLProxyModel,
    PairTableSQLProxyModel,
    PairTableStyledProxyModel,
)
from bn_modeller.models.feature_sqltable_model import (
    FeatureSqlTableModel,
    PersistanceCheckableFeatureListProxyModel,
)
from bn_modeller.utils.correlation_colormap import CORRELATION_COLORMAP_KEY
from bn_modeller.utils.db_model_handler import (
    create_project_schema,
    import_dataframe_to_db,
)
from bn_modeller.utils.model_adapters import tablemodel_to_dataframe
from bn_modeller.utils.settings_service import SettingsService
from bn_modeller.widgets.plots import CorrelationHeatmapView

# corr(A, B) = +1, corr(A, C) = -1, corr(A, B) == Pearson == Spearman.
# D is constant: every Spearman pair involving D is undefined (NaN).
BASELINE_FRAME = pd.DataFrame(
    {
        "A": [1.0, 2.0, 3.0, 4.0],
        "B": [2.0, 4.0, 6.0, 8.0],
        "C": [-1.0, -2.0, -3.0, -4.0],
        "D": [1.0, 1.0, 1.0, 1.0],
    },
    index=pd.Index(range(4), dtype=int),
)

# A and B never have an observed value in the same sample.
DISJOINT_FRAME = pd.DataFrame(
    {
        "A": [1.0, np.nan, 3.0, np.nan],
        "B": [np.nan, 2.0, np.nan, 4.0],
    },
    index=pd.Index(range(4), dtype=int),
)

# Noisy, not rank-1 collinear: pairwise partial correlations differ from
# the Spearman/Pearson matrices, so a partial-correlation expectation
# cannot pass by matrix coincidence.
PARTIAL_FRAME = pd.DataFrame(
    {
        "A": [1.0, 2.0, 3.0, 4.0, 5.0],
        "B": [2.1, 3.8, 6.3, 7.7, 10.2],
        "C": [-0.9, -2.3, -2.7, -4.4, -4.8],
    },
    index=pd.Index(range(5), dtype=int),
)

PLACEHOLDER_TEXT = "Select features to see the correlation heatmap."


@pytest.fixture
def settings(qtbot, tmp_path):
    """Redirect QSettings to an INI file inside tmp_path.

    setDefaultFormat/setPath are process-global, so the redirect must happen
    before the singleton is created; the stale singleton is dropped
    afterwards so the next test cannot reuse settings bound to an old
    tmp_path.
    """
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(
        QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path)
    )
    QCoreApplication.setOrganizationName("Digiratory")
    QCoreApplication.setApplicationName("bn_modeller_tests")
    SettingsService.reset_for_testing()
    yield
    SettingsService.reset_for_testing()


def _make_project_db(settings, tmp_path, frame):
    """Project database on the default Qt connection, seeded with *frame*."""
    db = QSqlDatabase.addDatabase("QSQLITE")
    db.setDatabaseName(str(tmp_path / "project.sqlite"))
    assert db.open()
    create_project_schema(db)
    import_dataframe_to_db(db, frame)
    # Creates the feature_dependency (pairs) table like _init_db does.
    DependencyManyToManySqlTableModel(db=db)
    yield db
    connection_name = db.connectionName()
    db.close()
    del db
    QSqlDatabase.removeDatabase(connection_name)


@pytest.fixture
def project_db(settings, tmp_path):
    yield from _make_project_db(settings, tmp_path, BASELINE_FRAME)


@pytest.fixture
def disjoint_db(settings, tmp_path):
    yield from _make_project_db(settings, tmp_path, DISJOINT_FRAME)


@pytest.fixture
def partial_db(settings, tmp_path):
    yield from _make_project_db(settings, tmp_path, PARTIAL_FRAME)


def _build_correlation_chain(db):
    """Full model chain replicating BayesianNetworkPageWidget.setModels.

    Import marks every feature active (checked), so all features are in the
    filter right after construction.
    """
    feature_model = FeatureSqlTableModel(db=db)
    feature_model.select()
    while feature_model.canFetchMore():
        feature_model.fetchMore()
    pair_model = PairTableSQLProxyModel(feature_model, db=db)
    styled_model = PairTableStyledProxyModel(pair_model)

    checkable_model = PersistanceCheckableFeatureListProxyModel()
    checkable_model.setSourceModel(styled_model.getFeatureSqlTableModel())

    filter_model = FilterPairTableSQLProxyModel()
    filter_model.setSourceModel(styled_model)
    filter_model.setFilterModel(
        checkable_model, feature_model.fieldIndex(FeatureSqlTableModel.column_id)
    )
    correlation_model = CorrelationSQLProxyModel(filter_model)
    return (
        feature_model,
        pair_model,
        styled_model,
        checkable_model,
        correlation_model,
    )


@pytest.fixture
def correlation_chain(project_db):
    return _build_correlation_chain(project_db)


@pytest.fixture
def disjoint_chain(disjoint_db):
    return _build_correlation_chain(disjoint_db)


@pytest.fixture
def partial_chain(partial_db):
    return _build_correlation_chain(partial_db)


def _set_feature_checked(checkable_model, row, checked):
    assert checkable_model.setData(
        checkable_model.index(row, 0), checked, Qt.ItemDataRole.CheckStateRole
    )


def _make_visible_view(qtbot, correlation_model):
    view = CorrelationHeatmapView()
    qtbot.addWidget(view)
    view.show()
    view.setModel(correlation_model)
    return view


def _drawn_image(view):
    images = view.mplCanvas.fig.axes[0].images
    assert len(images) == 1
    return images[0]


def _expected_matrix(correlation_model, role):
    return np.ma.masked_invalid(
        tablemodel_to_dataframe(correlation_model, role).to_numpy(dtype=float)
    )


def _expected_partial_matrix(frame, names):
    """Independent pairwise pingouin partial correlations on the samples.

    Computed straight from the raw data instead of through the model, so
    it can validate the Partial role value and not just its mapping.
    """
    df = frame.loc[:, list(names)].reset_index(drop=True)
    df.columns = range(df.shape[1])
    count = df.shape[1]
    matrix = np.eye(count, dtype=float)
    for i in range(count):
        for j in range(i + 1, count):
            covar = [c for c in range(count) if c not in (i, j)]
            try:
                result = pingouin.partial_corr(df, x=i, y=j, covar=covar)
                matrix[i, j] = matrix[j, i] = float(result["r"].iloc[0])
            except AssertionError:
                matrix[i, j] = matrix[j, i] = np.nan
    return matrix


def _assert_matrix_equal(actual, expected):
    """Compare possibly masked correlation matrices, mask first."""
    actual = np.ma.asarray(actual)
    expected = np.ma.asarray(expected)
    np.testing.assert_array_equal(
        np.ma.getmaskarray(actual), np.ma.getmaskarray(expected)
    )
    observed = ~np.ma.getmaskarray(actual)
    np.testing.assert_allclose(
        np.ma.getdata(actual)[observed], np.ma.getdata(expected)[observed]
    )


def test_heatmap_view_constructs(qtbot, settings):
    """Smoke: the view can be created without a model."""
    view = CorrelationHeatmapView()
    qtbot.addWidget(view)
    assert view.matrixComboBox.currentIndex() == 0
    assert view.matrixComboBox.count() == 3


def test_heatmap_follows_selection(qtbot, correlation_chain):
    """The heatmap redraws when the checked feature set changes."""
    _, _, _, checkable_model, correlation_model = correlation_chain
    _set_feature_checked(checkable_model, 2, False)
    _set_feature_checked(checkable_model, 3, False)

    view = _make_visible_view(qtbot, correlation_model)

    _assert_matrix_equal(view.mplCanvas.last_matrix, np.array([[1.0, 1.0], [1.0, 1.0]]))
    assert view.mplCanvas.last_labels == ["A", "B"]
    assert view.mplCanvas.last_title == "Spearman rank correlation"
    _assert_matrix_equal(
        _drawn_image(view).get_array(),
        np.ma.masked_invalid(np.array([[1.0, 1.0], [1.0, 1.0]])),
    )

    with qtbot.waitSignal(correlation_model.featuresInvalidated):
        _set_feature_checked(checkable_model, 1, False)

    assert correlation_model.rowCount() == 1
    _assert_matrix_equal(view.mplCanvas.last_matrix, np.array([[1.0]]))
    assert view.mplCanvas.last_labels == ["A"]


def test_matrix_selector_switches_role(qtbot, correlation_chain):
    """Each selector entry draws the matrix of its model role."""
    _, _, _, checkable_model, correlation_model = correlation_chain
    _set_feature_checked(checkable_model, 3, False)

    view = _make_visible_view(qtbot, correlation_model)

    roles = CorrelationHeatmapView.matrixSelectorMapping
    for index, role in enumerate(roles):
        view.matrixComboBox.setCurrentIndex(index)
        _assert_matrix_equal(
            view.mplCanvas.last_matrix, _expected_matrix(correlation_model, role)
        )
        if role == CorrelationSQLProxyModel.PartialCorrRole:
            # The production-path comparison above only proves the role
            # mapping; also compare against an independent computation.
            _assert_matrix_equal(
                view.mplCanvas.last_matrix,
                _expected_partial_matrix(BASELINE_FRAME, ["A", "B", "C"]),
            )
        assert view.mplCanvas.last_labels == ["A", "B", "C"]
        assert view.mplCanvas.last_title == (
            CorrelationHeatmapView.matrixSelectorPlotTitles[index]
        )

    # Redraws must reuse the single colorbar instead of stacking axes.
    assert len(view.mplCanvas.fig.axes) == 2
    view.matrixComboBox.setCurrentIndex(0)
    assert len(view.mplCanvas.fig.axes) == 2


def test_partial_selector_matches_independent_pingouin(qtbot, partial_chain):
    """The Partial plot equals pingouin on the raw samples, not the model.

    PARTIAL_FRAME is not rank-1 collinear, so the partial matrix differs
    from the Spearman/Pearson matrices and cannot pass by coincidence.
    """
    _, _, _, _, correlation_model = partial_chain

    view = _make_visible_view(qtbot, correlation_model)
    view.matrixComboBox.setCurrentIndex(1)

    names = list(PARTIAL_FRAME.columns)
    expected = _expected_partial_matrix(PARTIAL_FRAME, names)
    _assert_matrix_equal(view.mplCanvas.last_matrix, expected)

    spearmanMatrix = np.eye(len(names), dtype=float)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            statistic = stats.spearmanr(
                PARTIAL_FRAME.iloc[:, i], PARTIAL_FRAME.iloc[:, j]
            ).statistic
            spearmanMatrix[i, j] = spearmanMatrix[j, i] = statistic
    assert not np.allclose(expected, spearmanMatrix)


def test_tick_labels_rotated_45(qtbot, correlation_chain):
    """X tick labels are rotated 45 degrees to save horizontal space."""
    _, _, _, _, correlation_model = correlation_chain

    view = _make_visible_view(qtbot, correlation_model)
    ax = view.mplCanvas.fig.axes[0]
    for tick in ax.get_xticklabels():
        assert tick.get_rotation() == 45
        assert tick.get_ha() == "right"
    for tick in ax.get_yticklabels():
        assert tick.get_rotation() == 0


def test_canvas_relays_out_on_resize(qtbot, correlation_chain):
    """Resizing the widget re-runs the figure layout and redraws."""
    _, _, _, _, correlation_model = correlation_chain

    view = _make_visible_view(qtbot, correlation_model)
    view.resize(400, 400)
    # The relayout is debounced; let the timer settle before measuring.
    qtbot.wait(250)

    def axes_pixel_width():
        ax = view.mplCanvas.fig.axes[0]
        return ax.get_position().width * view.mplCanvas.fig.bbox.width

    before = axes_pixel_width()
    view.resize(1200, 400)
    qtbot.waitUntil(lambda: axes_pixel_width() > before * 1.5, timeout=2000)

    assert len(view.mplCanvas.fig.axes) == 2


def test_nan_cells_masked(qtbot, correlation_chain):
    """Constant features yield NaN Spearman cells drawn as masked cells."""
    _, _, _, checkable_model, correlation_model = correlation_chain
    _set_feature_checked(checkable_model, 1, False)
    _set_feature_checked(checkable_model, 2, False)

    view = _make_visible_view(qtbot, correlation_model)

    expected_mask = np.array([[False, True], [True, True]])
    np.testing.assert_array_equal(
        np.ma.getmaskarray(view.mplCanvas.last_matrix), expected_mask
    )
    # Rendering path: the image carries the same mask, unmasked cells intact.
    image_array = np.ma.asarray(_drawn_image(view).get_array())
    np.testing.assert_array_equal(np.ma.getmaskarray(image_array), expected_mask)
    assert image_array[~expected_mask].tolist() == [1.0]


def test_colormap_setting_updates_heatmap(qtbot, correlation_chain):
    """depTable/colormap writes recolor the heatmap; invalid names fall back."""
    _, _, _, _, correlation_model = correlation_chain

    view = _make_visible_view(qtbot, correlation_model)
    assert _drawn_image(view).get_cmap().name == "coolwarm"

    assert SettingsService.instance().set_value(CORRELATION_COLORMAP_KEY, "viridis")
    assert _drawn_image(view).get_cmap().name == "viridis"

    assert SettingsService.instance().set_value(
        CORRELATION_COLORMAP_KEY, "not-a-colormap"
    )
    assert _drawn_image(view).get_cmap().name == "coolwarm"
    _assert_matrix_equal(
        view.mplCanvas.last_matrix,
        _expected_matrix(correlation_model, PairTableSQLProxyModel.SpearmanCorrRole),
    )


def test_empty_selection_shows_placeholder(qtbot, correlation_chain):
    """No checked features: placeholder instead of a crash or empty plot."""
    _, _, _, checkable_model, correlation_model = correlation_chain
    for row in range(4):
        _set_feature_checked(checkable_model, row, False)

    view = _make_visible_view(qtbot, correlation_model)

    assert correlation_model.rowCount() == 0
    assert len(view.mplCanvas.fig.axes) == 1
    assert len(view.mplCanvas.fig.axes[0].images) == 0
    assert view.mplCanvas.last_matrix is None
    assert view.mplCanvas.fig.axes[0].texts[0].get_text() == PLACEHOLDER_TEXT


def test_partial_single_feature_is_nan(correlation_chain):
    """PartialCorrRole degrades to NaN instead of raising for one feature."""
    _, _, _, checkable_model, correlation_model = correlation_chain
    for row in range(1, 4):
        _set_feature_checked(checkable_model, row, False)

    assert correlation_model.rowCount() == 1
    value = correlation_model.data(
        correlation_model.index(0, 0), CorrelationSQLProxyModel.PartialCorrRole
    )
    assert np.isnan(value)


def test_spearman_disjoint_missingness_is_nan(qtbot, disjoint_chain):
    """A pair without jointly-observed samples reads NaN, not an exception."""
    _, pair_model, _, checkable_model, correlation_model = disjoint_chain

    assert correlation_model.rowCount() == 2
    assert np.isnan(
        pair_model.data(pair_model.index(0, 1), PairTableSQLProxyModel.SpearmanCorrRole)
    )
    assert np.isnan(
        pair_model.data(
            pair_model.index(0, 1), PairTableSQLProxyModel.SpearmanPValueRole
        )
    )
    # The lazy Pearson path must degrade to NaN too, not raise a KeyError.
    assert np.isnan(
        pair_model.data(pair_model.index(0, 1), PairTableSQLProxyModel.PearsonCorrRole)
    )
    assert np.isnan(
        pair_model.data(
            pair_model.index(0, 1), PairTableSQLProxyModel.PearsonPValueRole
        )
    )

    view = _make_visible_view(qtbot, correlation_model)
    np.testing.assert_array_equal(
        np.ma.getmaskarray(view.mplCanvas.last_matrix),
        np.array([[False, True], [True, False]]),
    )


def test_warm_caches_match_direct_scipy(project_db):
    """Warm-path cache values equal direct scipy computations on the data."""
    _, pair_model, _, _, correlation_model = _build_correlation_chain(project_db)
    correlation_model.warmPairCorrelationCaches()

    featureCount = pair_model._getFeaturesCount()
    for r in range(featureCount):
        assert (
            pair_model.headerData(r, Qt.Orientation.Horizontal)
            == BASELINE_FRAME.columns[r]
        )
    assert correlation_model.rowCount() == featureCount

    for r in range(correlation_model.rowCount()):
        for c in range(correlation_model.columnCount()):
            index = correlation_model.index(r, c)
            first = BASELINE_FRAME.iloc[:, r].to_numpy(dtype=float)
            second = BASELINE_FRAME.iloc[:, c].to_numpy(dtype=float)
            nas = np.logical_or(np.isnan(first), np.isnan(second))

            expected = {}
            try:
                spearmanrCorr = stats.spearmanr(first[~nas], second[~nas])
                expected[PairTableSQLProxyModel.SpearmanCorrRole] = (
                    spearmanrCorr.statistic
                )
                expected[PairTableSQLProxyModel.SpearmanPValueRole] = (
                    spearmanrCorr.pvalue
                )
            except ValueError:
                expected[PairTableSQLProxyModel.SpearmanCorrRole] = np.nan
                expected[PairTableSQLProxyModel.SpearmanPValueRole] = np.nan
            try:
                pearsonCorr = stats.pearsonr(first[~nas], second[~nas])
                expected[PairTableSQLProxyModel.PearsonCorrRole] = (
                    pearsonCorr.correlation
                )
                expected[PairTableSQLProxyModel.PearsonPValueRole] = pearsonCorr.pvalue
            except ValueError:
                expected[PairTableSQLProxyModel.PearsonCorrRole] = np.nan
                expected[PairTableSQLProxyModel.PearsonPValueRole] = np.nan

            for role, value in expected.items():
                actual = correlation_model.data(index, role)
                if np.isnan(value):
                    assert np.isnan(actual)
                else:
                    assert actual == pytest.approx(value)


def test_warm_covers_full_matrix_without_per_pair_queries(project_db, monkeypatch):
    """Both cache key orders are warmed; matrix reads never hit per-pair SQL."""
    _, pair_model, _, _, correlation_model = _build_correlation_chain(project_db)
    correlation_model.warmPairCorrelationCaches()

    def fail(*args, **kwargs):
        raise AssertionError("per-pair samples query after warm")

    monkeypatch.setattr(pair_model, "_getFeaturePairSamples", fail)
    for r in range(correlation_model.rowCount()):
        for c in range(correlation_model.columnCount()):
            index = correlation_model.index(r, c)
            for role in (
                PairTableSQLProxyModel.SpearmanCorrRole,
                PairTableSQLProxyModel.SpearmanPValueRole,
                PairTableSQLProxyModel.PearsonCorrRole,
                PairTableSQLProxyModel.PearsonPValueRole,
            ):
                correlation_model.data(index, role)


def test_warm_skips_refetch_when_all_cached(project_db, monkeypatch):
    """A second warm call must not re-read the samples table."""
    _, pair_model, _, _, correlation_model = _build_correlation_chain(project_db)
    correlation_model.warmPairCorrelationCaches()

    def fail(*args, **kwargs):
        raise AssertionError("samples table re-fetched although caches are warm")

    monkeypatch.setattr(pair_model, "_getAllFeatureSamples", fail)
    correlation_model.warmPairCorrelationCaches()


def test_warm_computes_each_coefficient_once_per_pair(project_db, monkeypatch):
    """One scipy computation per unordered pair fills both matrix cells."""
    _, _, _, _, correlation_model = _build_correlation_chain(project_db)

    counts = {"spearman": 0, "pearson": 0}
    realSpearman = stats.spearmanr
    realPearson = stats.pearsonr

    def countingSpearman(*args, **kwargs):
        counts["spearman"] += 1
        return realSpearman(*args, **kwargs)

    def countingPearson(*args, **kwargs):
        counts["pearson"] += 1
        return realPearson(*args, **kwargs)

    monkeypatch.setattr(stats, "spearmanr", countingSpearman)
    monkeypatch.setattr(stats, "pearsonr", countingPearson)
    correlation_model.warmPairCorrelationCaches()

    featureCount = correlation_model.rowCount()
    unorderedPairs = featureCount * (featureCount + 1) // 2
    assert counts["spearman"] == unorderedPairs
    assert counts["pearson"] == unorderedPairs


def test_warm_selected_role_only(project_db, monkeypatch):
    """Warming one role computes only that role's coefficient."""
    _, _, _, _, correlation_model = _build_correlation_chain(project_db)

    counts = {"spearman": 0, "pearson": 0}
    realSpearman = stats.spearmanr
    realPearson = stats.pearsonr

    def countingSpearman(*args, **kwargs):
        counts["spearman"] += 1
        return realSpearman(*args, **kwargs)

    def countingPearson(*args, **kwargs):
        counts["pearson"] += 1
        return realPearson(*args, **kwargs)

    monkeypatch.setattr(stats, "spearmanr", countingSpearman)
    monkeypatch.setattr(stats, "pearsonr", countingPearson)
    correlation_model.warmPairCorrelationCaches(PairTableSQLProxyModel.SpearmanCorrRole)

    featureCount = correlation_model.rowCount()
    unorderedPairs = featureCount * (featureCount + 1) // 2
    assert counts["spearman"] == unorderedPairs
    assert counts["pearson"] == 0


def test_warm_partial_role_skips_pair_query(project_db, monkeypatch):
    """The Partial role needs no per-pair caches: skip the samples query."""
    _, pair_model, _, _, correlation_model = _build_correlation_chain(project_db)

    def fail(*args, **kwargs):
        raise AssertionError("samples query for the Partial role")

    monkeypatch.setattr(pair_model, "_getAllFeatureSamples", fail)
    correlation_model.warmPairCorrelationCaches(
        CorrelationSQLProxyModel.PartialCorrRole
    )
