"""Shared fixtures for the new Qt test modules.

The pre-existing Qt test modules carry their own local copies of these
fixtures (local fixtures take precedence over conftest), so they are left
untouched.
"""

import pandas as pd
import pytest
from PySide6.QtCore import QCoreApplication, QSettings
from PySide6.QtSql import QSqlDatabase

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
from bn_modeller.utils.db_model_handler import (
    create_project_schema,
    import_dataframe_to_db,
)
from bn_modeller.utils.settings_service import SettingsService

# corr(A, B) = +1, corr(A, C) = -1, D is constant: every pair involving D
# is undefined (NaN).
BASELINE_FRAME = pd.DataFrame(
    {
        "A": [1.0, 2.0, 3.0, 4.0],
        "B": [2.0, 4.0, 6.0, 8.0],
        "C": [-1.0, -2.0, -3.0, -4.0],
        "D": [1.0, 1.0, 1.0, 1.0],
    },
    index=pd.Index(range(4), dtype=int),
)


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


@pytest.fixture
def frame():
    """Data frame imported into the project database."""
    return BASELINE_FRAME


@pytest.fixture
def project_db(settings, tmp_path, frame):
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


def build_correlation_chain(db):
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
    return build_correlation_chain(project_db)
