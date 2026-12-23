from typing import Any

import numpy as np
import pandas as pd
from PySide6.QtCore import (
    QAbstractTableModel,
    QByteArray,
    QIdentityProxyModel,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QSortFilterProxyModel,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtSql import QSqlDatabase, QSqlQuery, QSqlRelationalTableModel
from scipy import stats

from bn_modeller.models.feature_sqltable_model import (
    FeatureSqlTableModel,
    PersistanceCheckableFeatureListProxyModel,
)
from bn_modeller.models.sample_sqltable_model import SampleSqlTableModel
from bn_modeller.utils.model_adapters import tablemodel_to_dataframe


class DependencyManyToManySqlTableModel(QSqlRelationalTableModel):
    table_name = "feature_dependency"
    column_source_feature_id = "source_feature_id"
    column_target_feature_id = "target_feature_id"

    def __init__(self, parent: QObject = None, db: QSqlDatabase = None):
        super().__init__(parent, db)

        query = QSqlQuery(
            f"CREATE TABLE IF NOT EXISTS {DependencyManyToManySqlTableModel.table_name} (\
                          {DependencyManyToManySqlTableModel.column_source_feature_id} INTEGER NOT NULL, \
                          {DependencyManyToManySqlTableModel.column_target_feature_id} INTEGER NOT NULL, \
                          PRIMARY KEY ({DependencyManyToManySqlTableModel.column_source_feature_id}, {DependencyManyToManySqlTableModel.column_target_feature_id}), \
                          FOREIGN KEY({DependencyManyToManySqlTableModel.column_source_feature_id}) REFERENCES {FeatureSqlTableModel.table_name}({FeatureSqlTableModel.column_id})\
                          FOREIGN KEY({DependencyManyToManySqlTableModel.column_target_feature_id}) REFERENCES {FeatureSqlTableModel.table_name}({FeatureSqlTableModel.column_id})\
                          );\
                          "
        )

        if not query.exec():
            raise RuntimeError(f"Unable to connect to DB: {query.lastError()}")
        self.setTable(DependencyManyToManySqlTableModel.table_name)


class PairTableSQLProxyModel(QAbstractTableModel):
    pairs_table_name = DependencyManyToManySqlTableModel.table_name
    samples_table_name = SampleSqlTableModel.table_name

    index_tbl_cls = FeatureSqlTableModel
    index_table_name = index_tbl_cls.table_name

    column_source_feature_id = (
        DependencyManyToManySqlTableModel.column_source_feature_id
    )
    column_target_feature_id = (
        DependencyManyToManySqlTableModel.column_target_feature_id
    )

    ValuePairsRole = Qt.ItemDataRole.UserRole + 1
    PearsonCorrRole = Qt.ItemDataRole.UserRole + 2
    SpearmanCorrRole = Qt.ItemDataRole.UserRole + 3
    PearsonPValueRole = Qt.ItemDataRole.UserRole + 4
    SpearmanPValueRole = Qt.ItemDataRole.UserRole + 5

    def __init__(
        self,
        featureSqlTableModel: FeatureSqlTableModel,
        parent: QObject = None,
        db: QSqlDatabase = None,
    ):
        super().__init__(parent)
        self._db = db
        self._featureSqlTableModel = featureSqlTableModel

        self._cacheConnectionState = {}
        self._cacheValuePairsRole = {}

        self._cachePearsonCorrRole = {}
        self._cachePearsonPValueRole = {}

        self._cacheSpearmanCorrRole = {}
        self._cacheSpearmanPValueRole = {}

    def getFeatureSqlTableModel(self):
        return self._featureSqlTableModel

    def getSamplesDataFrame(self) -> pd.DataFrame:
        """Assemble the samples table from the database.

        Columns are the feature names (in feature order); the index holds
        the original sample ids (ascending), so rows stay traceable to the
        source samples. Missing feature values are NaN.

        Returns:
            pd.DataFrame: Samples per feature, indexed by sample id.
        """
        pivoted = self._getAllFeatureSamples()
        names = []
        columns = []
        for feature_index in range(self._getFeaturesCount()):
            names.append(self._getFeatureName(feature_index))
            feature_id = self._rowToFeatureId(feature_index)
            if pivoted.empty or feature_id not in pivoted.columns:
                columns.append(np.full(len(pivoted), np.nan))
            else:
                columns.append(pivoted[feature_id].to_numpy())

        # Positional keys keep duplicated feature names from collapsing
        # columns before the rename.
        samples = pd.DataFrame(
            {i: column for i, column in enumerate(columns)}, index=pivoted.index
        )
        samples.columns = names
        return samples

    def warmCorrelationCaches(self, featureIds: list[int], roles: set[int]) -> None:
        """Precompute the requested correlation caches for the feature ids.

        Reads all samples with a single query instead of one query per
        pair; the cached values are identical to the per-pair data() path
        (pairwise-complete observations, ValueError degrades to NaN).
        Correlation matrices are symmetric: each coefficient in *roles*
        is computed once per pair and stored under both cache key orders.
        """
        if not featureIds:
            return
        warmSpearman = PairTableSQLProxyModel.SpearmanCorrRole in roles
        warmPearson = PairTableSQLProxyModel.PearsonCorrRole in roles
        pairKeys = []
        for i, firstFeatureId in enumerate(featureIds):
            for secondFeatureId in featureIds[i:]:
                pairKeys.extend(
                    (
                        (firstFeatureId, secondFeatureId),
                        (secondFeatureId, firstFeatureId),
                    )
                )
        needsSpearman = warmSpearman and any(
            key not in self._cacheSpearmanCorrRole for key in pairKeys
        )
        needsPearson = warmPearson and any(
            key not in self._cachePearsonCorrRole for key in pairKeys
        )
        if not needsSpearman and not needsPearson:
            return
        pivoted = self._getAllFeatureSamples()
        columns = {}
        for feature_id in set(featureIds):
            if pivoted.empty or feature_id not in pivoted.columns:
                columns[feature_id] = np.full(len(pivoted), np.nan)
            else:
                columns[feature_id] = np.asarray(
                    pivoted[feature_id].to_numpy(), dtype=float
                )
        for i, firstFeatureId in enumerate(featureIds):
            for secondFeatureId in featureIds[i:]:
                firstValues = columns[firstFeatureId]
                secondValues = columns[secondFeatureId]
                pairKeys = (
                    (firstFeatureId, secondFeatureId),
                    (secondFeatureId, firstFeatureId),
                )
                if warmSpearman:
                    missingSpearman = [
                        key
                        for key in pairKeys
                        if key not in self._cacheSpearmanCorrRole
                    ]
                    if missingSpearman:
                        # spearmanr is symmetric: one computation fills
                        # both matrix cells.
                        statistic, pvalue = self._computeSpearmanPair(
                            firstValues, secondValues
                        )
                        for key in missingSpearman:
                            self._cacheSpearmanCorrRole[key] = statistic
                            self._cacheSpearmanPValueRole[key] = pvalue
                if warmPearson:
                    missingPearson = [
                        key for key in pairKeys if key not in self._cachePearsonCorrRole
                    ]
                    if missingPearson:
                        correlation, pvalue = self._computePearsonPair(
                            firstValues, secondValues
                        )
                        for key in missingPearson:
                            self._cachePearsonCorrRole[key] = correlation
                            self._cachePearsonPValueRole[key] = pvalue

    @staticmethod
    def _computeSpearmanPair(firstValues, secondValues):
        """Compute the Spearman statistic/pvalue for one pair.

        Shared by the per-pair data() path and warmCorrelationCaches so
        both fill identical cache entries.
        """
        nas = np.logical_or(np.isnan(firstValues), np.isnan(secondValues))
        try:
            spearmanrCorr = stats.spearmanr(firstValues[~nas], secondValues[~nas])
            return spearmanrCorr.statistic, spearmanrCorr.pvalue
        except ValueError:
            return np.nan, np.nan

    @staticmethod
    def _computePearsonPair(firstValues, secondValues):
        """Compute the Pearson correlation/pvalue for one pair.

        Shared by the per-pair data() path and warmCorrelationCaches so
        both fill identical cache entries.
        """
        nas = np.logical_or(np.isnan(firstValues), np.isnan(secondValues))
        try:
            pearsonCorr = stats.pearsonr(firstValues[~nas], secondValues[~nas])
            return pearsonCorr.correlation, pearsonCorr.pvalue
        except ValueError:
            return np.nan, np.nan

    def columnCount(self, index: QModelIndex = QModelIndex()) -> int:
        return self._getFeaturesCount()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return self._getFeaturesCount()

    def data(self, item: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if role == Qt.ItemDataRole.CheckStateRole:
            return (
                Qt.CheckState.Checked
                if self._getConnectionState(item)
                else Qt.CheckState.Unchecked
            )
        elif role == self.ValuePairsRole:
            firstFeatureId, secondFeatureId = self._indexToId(index=item)
            if (firstFeatureId, secondFeatureId) not in self._cacheValuePairsRole:
                self._cacheValuePairsRole[(firstFeatureId, secondFeatureId)] = (
                    self._getFeaturePairSamples(firstFeatureId, secondFeatureId)
                )
            return self._cacheValuePairsRole[(firstFeatureId, secondFeatureId)]
        elif role == self.PearsonCorrRole:
            firstFeatureId, secondFeatureId = self._indexToId(index=item)
            if (firstFeatureId, secondFeatureId) not in self._cachePearsonCorrRole:
                values_np = self.data(item=item, role=self.ValuePairsRole)
                correlation, pvalue = self._computePearsonPair(
                    values_np[0], values_np[1]
                )
                self._cachePearsonCorrRole[(firstFeatureId, secondFeatureId)] = (
                    correlation
                )
                self._cachePearsonPValueRole[(firstFeatureId, secondFeatureId)] = pvalue
            return self._cachePearsonCorrRole[(firstFeatureId, secondFeatureId)]
        elif role == self.PearsonPValueRole:
            firstFeatureId, secondFeatureId = self._indexToId(index=item)
            if (firstFeatureId, secondFeatureId) not in self._cachePearsonPValueRole:
                self.data(item=item, role=self.PearsonCorrRole)
            return self._cachePearsonPValueRole[(firstFeatureId, secondFeatureId)]
        elif role == self.SpearmanCorrRole:
            firstFeatureId, secondFeatureId = self._indexToId(index=item)
            if (firstFeatureId, secondFeatureId) not in self._cacheSpearmanCorrRole:
                values_np = self.data(item=item, role=self.ValuePairsRole)
                statistic, pvalue = self._computeSpearmanPair(
                    values_np[0], values_np[1]
                )
                self._cacheSpearmanCorrRole[(firstFeatureId, secondFeatureId)] = (
                    statistic
                )
                self._cacheSpearmanPValueRole[(firstFeatureId, secondFeatureId)] = (
                    pvalue
                )
            return self._cacheSpearmanCorrRole[(firstFeatureId, secondFeatureId)]
        elif role == self.SpearmanPValueRole:
            firstFeatureId, secondFeatureId = self._indexToId(index=item)
            if (firstFeatureId, secondFeatureId) not in self._cacheSpearmanPValueRole:
                self.data(item=item, role=self.SpearmanCorrRole)
            return self._cacheSpearmanPValueRole[(firstFeatureId, secondFeatureId)]
        return None

    def setData(
        self, index: QModelIndex, value: Any, role: int = Qt.ItemDataRole.DisplayRole
    ):
        if role == Qt.ItemDataRole.DisplayRole:
            return
        elif role == Qt.ItemDataRole.CheckStateRole:
            if bool(value):
                self._setConnection(index)
            else:
                self._removeConnection(index)
        self.dataChanged.emit(index, index, role)
        return True

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if role == Qt.ItemDataRole.DisplayRole:
            return self._getFeatureName(section)
        return None

    def flags(self, index: QModelIndex):
        if not index.isValid():
            return Qt.ItemFlag.ItemIsEnabled

        return (
            Qt.ItemFlag.ItemIsUserCheckable
            | Qt.ItemFlag.ItemIsEnabled & ~Qt.ItemFlag.ItemIsEditable
        )

    def roleNames(self) -> dict[int, QByteArray]:
        d = {}
        d[Qt.ItemDataRole.DisplayRole] = "display".encode()
        d[Qt.ItemDataRole.CheckStateRole] = "CheckState".encode()

        d[self.ValuePairsRole] = "Values".encode()
        d[self.PearsonCorrRole] = "PearsonCorr".encode()
        d[self.SpearmanCorrRole] = "SpearmanCorr".encode()
        d[self.PearsonPValueRole] = "PearsonPValue".encode()
        d[self.SpearmanPValueRole] = "SpearmanPValue".encode()
        return d

    def setHeaderData(
        self,
        section: int,
        orientation: Qt.Orientation,
        value: Any,
        role: int = Qt.ItemDataRole.EditRole,
    ) -> bool:
        pass

    def canFetchMore(self, parent: QModelIndex = QModelIndex()) -> bool:
        return False

    def fetchMore(self, parent: QModelIndex = QModelIndex()) -> None:
        return

    def insertColumns(
        self, column: int, count: int, parent: QModelIndex = QModelIndex()
    ) -> bool:
        raise NotImplementedError("insertColumns is not supported")

    def removeColumns(
        self, column: int, count: int, parent: QModelIndex = QModelIndex()
    ) -> bool:
        raise NotImplementedError("removeColumns is not supported")

    def _getConnectionState(self, index: QModelIndex):
        source_id, target_id = self._indexToId(index)
        key = (source_id, target_id)
        if key not in self._cacheConnectionState:
            query = QSqlQuery(
                f"SELECT COUNT(*) FROM {self.pairs_table_name} WHERE {self.column_source_feature_id} = {source_id} AND {self.column_target_feature_id} = {target_id};",
                self._db,
            )
            if not query.exec():
                raise RuntimeError(
                    f"Unable to retrieve row count from DB: {query.lastError()}"
                )
            query.next()
            self._cacheConnectionState[key] = bool(query.value(0))
        return self._cacheConnectionState[key]

    def _setConnection(self, index: QModelIndex):
        source_id, target_id = self._indexToId(index)
        query = QSqlQuery(
            f"INSERT INTO {self.pairs_table_name}({self.column_source_feature_id}, {self.column_target_feature_id}) VALUES ({source_id}, {target_id}) ON CONFLICT DO NOTHING;",
            self._db,
        )
        if not query.exec():
            raise RuntimeError(
                f"Unable to retrieve row count from DB: {query.lastError()}"
            )
        self._cacheConnectionState[(source_id, target_id)] = True

    def _removeConnection(self, index: QModelIndex):
        source_id, target_id = self._indexToId(index)
        query = QSqlQuery(
            f"DELETE FROM {self.pairs_table_name} WHERE {self.column_source_feature_id} = {source_id} AND {self.column_target_feature_id} = {target_id};",
            self._db,
        )
        if not query.exec():
            raise RuntimeError(
                f"Unable to retrieve row count from DB: {query.lastError()}"
            )
        self._cacheConnectionState[(source_id, target_id)] = False

    def _rowToFeatureId(self, feature_index: int):
        return self._featureSqlTableModel.data(
            self._featureSqlTableModel.index(
                feature_index,
                self._featureSqlTableModel.fieldIndex(
                    self._featureSqlTableModel.column_id
                ),
            )
        )

    def _indexToId(self, index: QModelIndex) -> tuple[int, int]:
        source_id = self._featureSqlTableModel.data(
            self._featureSqlTableModel.index(
                index.row(),
                self._featureSqlTableModel.fieldIndex(
                    self._featureSqlTableModel.column_id
                ),
            )
        )
        target_id = self._featureSqlTableModel.data(
            self._featureSqlTableModel.index(
                index.column(),
                self._featureSqlTableModel.fieldIndex(
                    self._featureSqlTableModel.column_id
                ),
            )
        )
        return (source_id, target_id)

    def _getFeaturesCount(self):
        query = QSqlQuery(f"SELECT COUNT(*) FROM {self.index_table_name};", self._db)
        if not query.exec():
            raise RuntimeError(
                f"Unable to retrieve row count from DB: {query.lastError()}"
            )
        query.next()
        return query.value(0)

    def _getFeatureName(self, feature_index: int):
        v = self._featureSqlTableModel.data(
            self._featureSqlTableModel.index(
                feature_index,
                self._featureSqlTableModel.fieldIndex(
                    self._featureSqlTableModel.column_name
                ),
            )
        )
        return v

    @staticmethod
    def _convertFeatureValue(featureValue) -> float:
        """Convert a raw DB sample value to float (NaN when missing)."""
        if featureValue is None:
            # SQL NULL marks a sample without a value for this feature
            return np.nan
        if isinstance(featureValue, str):
            return float(featureValue) if len(featureValue) > 0 else np.nan
        if isinstance(featureValue, float):
            return float(featureValue)
        raise RuntimeError(f"Unexpected type for sample value: {type(featureValue)}")

    def _getAllFeatureSamples(self) -> pd.DataFrame:
        """Fetch all sample values with a single query, pivoted per feature.

        Returns:
            pd.DataFrame: index = sample id (ascending), columns = feature id;
            missing feature values are NaN.
        """
        query = QSqlQuery(
            f"select\
            s.{SampleSqlTableModel.column_sample_id} sampleId,\
            s.{SampleSqlTableModel.column_feature_id} featureId,\
            s.{SampleSqlTableModel.column_value} feature\
            from {SampleSqlTableModel.table_name} as s\
            join {FeatureSqlTableModel.table_name} as f \
            on f.{FeatureSqlTableModel.column_id}=s.{SampleSqlTableModel.column_feature_id}\
            order by sampleId\
            ",
            self._db,
        )
        if not query.exec():
            raise RuntimeError(
                f"Unable to retrieve samples from DB: {query.lastError()}"
            )
        records = []
        while query.next():
            records.append(
                (
                    query.value(0),
                    query.value(1),
                    self._convertFeatureValue(query.value(2)),
                )
            )
        if not records:
            return pd.DataFrame()
        frame = pd.DataFrame(records, columns=["sampleId", "featureId", "feature"])
        # Defensive: collapse duplicate (sample, feature) rows exactly like
        # the former per-feature GROUP BY ... max(...) queries did.
        frame = (
            frame.groupby(["sampleId", "featureId"], sort=True)["feature"]
            .max()
            .reset_index()
        )
        return frame.pivot(index="sampleId", columns="featureId", values="feature")

    def _getFeatureSamples(self, featureId: int) -> np.ndarray:
        query = QSqlQuery(
            f"select\
            s.{SampleSqlTableModel.column_sample_id} sampleId,\
            max(case when s.{SampleSqlTableModel.column_feature_id}={featureId} then s.{SampleSqlTableModel.column_value} end) feature\
            from {SampleSqlTableModel.table_name} as s\
            join {FeatureSqlTableModel.table_name} as f \
            on f.{FeatureSqlTableModel.column_id}=s.{SampleSqlTableModel.column_feature_id}\
            group by sampleId\
            order by sampleId\
            ",
            self._db,
        )
        if not query.exec():
            raise RuntimeError(
                f"Unable to retrieve row count from DB: {query.lastError()}"
            )
        featureFieldNo = query.record().indexOf("feature")
        values = []
        while query.next():
            values.append(self._convertFeatureValue(query.value(featureFieldNo)))
        return np.array(values)

    def _getFeaturePairSamples(
        self, firstFeatureId: int, secondFeatureId: int
    ) -> np.ndarray:
        if firstFeatureId == secondFeatureId:
            return np.tile(self._getFeatureSamples(firstFeatureId), (2, 1))

        query = QSqlQuery(
            f"select\
            s.{SampleSqlTableModel.column_sample_id} sampleId,\
            max(case when s.{SampleSqlTableModel.column_feature_id}={firstFeatureId} then s.{SampleSqlTableModel.column_value} end) firstFeature,\
            max(case when s.{SampleSqlTableModel.column_feature_id}={secondFeatureId} then s.{SampleSqlTableModel.column_value} end) secondFeature\
            from {SampleSqlTableModel.table_name} as s\
            join {FeatureSqlTableModel.table_name} as f \
            on f.{FeatureSqlTableModel.column_id}=s.{SampleSqlTableModel.column_feature_id}\
            group by sampleId\
            order by sampleId\
            ",
            self._db,
        )
        if not query.exec():
            raise RuntimeError(
                f"Unable to retrieve row count from DB: {query.lastError()}"
            )
        # sampleTdValueFieldNo = query.record().indexOf(
        #     {SampleSqlTableModel.column_sample_id})
        firstFeatureFieldNo = query.record().indexOf("firstFeature")
        secondFeatureFieldNo = query.record().indexOf("secondFeature")

        values = []
        while query.next():
            # sampleTdValue: int = query.value(sampleTdValueFieldNo)
            firstFeatureValue = query.value(firstFeatureFieldNo)
            if isinstance(firstFeatureValue, str):
                firstFeatureValue = (
                    float(firstFeatureValue) if len(firstFeatureValue) > 0 else np.nan
                )
            elif isinstance(firstFeatureValue, float):
                firstFeatureValue = float(firstFeatureValue)
            else:
                raise RuntimeError(
                    f"Unexpected type for firstFeatureFieldNo({firstFeatureFieldNo}): {type(firstFeatureValue)}"
                )

            secondFeatureValue = query.value(secondFeatureFieldNo)
            if isinstance(secondFeatureValue, str):
                secondFeatureValue = (
                    float(secondFeatureValue) if len(secondFeatureValue) > 0 else np.nan
                )
            elif isinstance(secondFeatureValue, float):
                secondFeatureValue = float(secondFeatureValue)
            else:
                raise RuntimeError(
                    f"Unexpected type for secondFeatureFieldNo({secondFeatureFieldNo}): {type(secondFeatureValue)}"
                )
            values.append([firstFeatureValue, secondFeatureValue])
        return np.array(values).T


class FilterPairTableSQLProxyModel(QSortFilterProxyModel):
    filterInvalidated = Signal()

    def __init__(self, parent: QObject = None):
        super().__init__(parent)
        self.booleanSet: dict[int, bool] = {}
        self._filterModel: PersistanceCheckableFeatureListProxyModel = None

    def filterModel(self) -> PersistanceCheckableFeatureListProxyModel:
        return self._filterModel

    def setFilterModel(
        self,
        filterModel: PersistanceCheckableFeatureListProxyModel,
        filterValueColumn: int,
    ):
        if self._filterModel is not None:
            self._filterModel.dataChanged.disconnect(self.invalidateCache)
        self._filterModel = filterModel
        self._filterValueColumn = filterValueColumn
        self._filterModel.dataChanged.connect(self.invalidateCache)
        self.invalidateCache()

    def filterAcceptsRow(
        self, source_row: int, source_parent: QModelIndex | QPersistentModelIndex
    ):
        index = self._filterModel.index(
            source_row, self.filterKeyColumn(), source_parent
        )
        return self._filter_cache.get(index.data(), False)

    def filterAcceptsColumn(
        self, source_column: int, source_parent: QModelIndex | QPersistentModelIndex
    ):
        index = self._filterModel.index(
            source_column, self.filterKeyColumn(), source_parent
        )
        return self._filter_cache.get(index.data(), False)

    @Slot(QModelIndex, QModelIndex, "QList<int>")
    def invalidateCache(
        self,
        topLeft: QModelIndex = None,
        bottomRight: QModelIndex = None,
        roles: list[int] = None,
    ):
        self._filter_cache = {}
        for rowIdx in range(self._filterModel.rowCount()):
            k = self._filterModel.data(
                self._filterModel.index(rowIdx, self._filterValueColumn)
            )
            v = self._filterModel.data(
                self._filterModel.index(rowIdx, self._filterValueColumn),
                role=Qt.ItemDataRole.CheckStateRole,
            )
            self._filter_cache[k] = v == Qt.CheckState.Checked
        self.invalidateFilter()
        self.filterInvalidated.emit()


class CorrelationSQLProxyModel(QIdentityProxyModel):
    partialCorrGeneralError = Signal()
    featuresInvalidated = Signal()
    PartialCorrRole = Qt.ItemDataRole.UserRole + 10
    PartialPValueRole = Qt.ItemDataRole.UserRole + 11

    def __init__(
        self, sourceModel: FilterPairTableSQLProxyModel, parent: QObject = None
    ):
        super().__init__(parent)
        self._partial_corr_matrix = None
        self._partial_corr_pvalue_matrix = None
        self.sourceModelChanged.connect(self._sourceModelChangedHandler)
        self.setSourceModel(sourceModel)

    def data(self, item: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if role == Qt.ItemDataRole.DisplayRole:
            spearmanCorr = self.data(
                item=item, role=PairTableSQLProxyModel.SpearmanCorrRole
            )
            partialCorr = self.data(item=item, role=self.PartialCorrRole)
            return f"{spearmanCorr:.2F} / {partialCorr:.2F}"
        elif role == self.PartialCorrRole:
            return self._partialPartialCorrelationMatrix()[item.row(), item.column()]
        elif role == self.PartialPValueRole:
            return self._partialPartialCorrelationPvalueMatrix()[
                item.row(), item.column()
            ]
        else:
            return super().data(item, role)

    def flags(self, index):
        return Qt.ItemFlag.ItemIsSelectable | super().flags(index)

    @Slot()
    def _sourceModelChangedHandler(self):
        # self.sourceModel().dataChanged.connect(self._invalidatePartialCorrelationMatrix)
        self.sourceModel().filterInvalidated.connect(
            self._invalidatePartialCorrelationMatrix
        )

    def _invalidatePartialCorrelationMatrix(self):
        """Invalidate the cached partial correlation matrix."""
        self._partial_corr_matrix = None
        self._partial_corr_pvalue_matrix = None
        # The feature set behind the matrix changed; let the pages that
        # extracted per-feature data (e.g. the prediction feature list)
        # re-extract it.
        self.featuresInvalidated.emit()

    def _pairTableModel(self):
        """Resolve the PairTableSQLProxyModel behind the proxy chain, if any."""
        model = self.sourceModel()
        while model is not None:
            if isinstance(model, PairTableSQLProxyModel):
                return model
            model = model.sourceModel()
        return None

    def warmPairCorrelationCaches(self, role: int = None) -> None:
        """Precompute per-pair correlation caches for the filtered features.

        Consumers that read the whole matrix (e.g. the correlation
        heatmap) otherwise trigger one samples query per pair; this
        resolves every filtered feature id once and lets
        PairTableSQLProxyModel warm the caches with a single samples
        query. Pass *role* to warm only the coefficients the consumer
        reads; the Partial role keeps no per-pair caches, so nothing is
        warmed for it.
        """
        pairModel = self._pairTableModel()
        if pairModel is None or self.rowCount() == 0:
            return
        warmRoles = {
            PairTableSQLProxyModel.SpearmanCorrRole,
            PairTableSQLProxyModel.PearsonCorrRole,
        }
        if role is not None:
            warmRoles &= {role}
        if not warmRoles:
            return
        featureIds = []
        for r in range(self.rowCount()):
            sourceIndex = self.mapToSource(self.index(r, 0))
            model = self.sourceModel()
            while model is not None and model is not pairModel:
                sourceIndex = model.mapToSource(sourceIndex)
                model = model.sourceModel()
            featureIds.append(pairModel._rowToFeatureId(sourceIndex.row()))
        pairModel.warmCorrelationCaches(featureIds, warmRoles)

    def _partialPartialCorrelationMatrix(self) -> np.ndarray:
        """Returns the cached partial correlation matrix. If it is not cached, it will be evaluated and cached.

        Returns:
            np.ndarray: Partial correlation matrix
        """
        if self._partial_corr_matrix is None:
            self._partial_corr_matrix, self._partial_corr_pvalue_matrix = (
                self._evaluatePartialCorrelationMatrix()
            )
        return self._partial_corr_matrix

    def _partialPartialCorrelationPvalueMatrix(self) -> np.ndarray:
        if self._partial_corr_pvalue_matrix is None:
            self._partial_corr_matrix, self._partial_corr_pvalue_matrix = (
                self._evaluatePartialCorrelationMatrix()
            )
        return self._partial_corr_pvalue_matrix

    def _evaluatePartialCorrelationMatrix(self) -> tuple[np.ndarray, np.ndarray]:
        """Evaluate the partial correlation matrix.

        Returns:
            np.ndarray: Partial correlation matrix.
        """
        # Registers the pandas partial_corr/pcorr accessors used below.
        import pingouin

        featuresCount = self.columnCount()
        if featuresCount <= 1:
            # With zero or one feature there is nothing to correlate;
            # return NaN matrices of the matching shape so role reads
            # degrade to NaN instead of raising.
            nanMatrix = np.full((featuresCount, featuresCount), np.nan)
            return nanMatrix, nanMatrix.copy()

        data_pd = pd.DataFrame(
            columns=[
                self.headerData(c, Qt.Orientation.Horizontal)
                for c in range(featuresCount)
            ]
        )

        d = {}
        for r in range(featuresCount):
            data_np = self.data(
                self.index(r, r), role=PairTableSQLProxyModel.ValuePairsRole
            )
            d[r] = data_np[0]
        df = pd.DataFrame(d)

        pcorrMatrix = np.eye(featuresCount, dtype=float)
        pvalMatrix = np.eye(featuresCount, dtype=float)

        hasNan = False
        for i in range(featuresCount):
            for j in range(i + 1, featuresCount):
                covar_features = list(range(featuresCount))
                covar_features.remove(i)
                covar_features.remove(j)
                try:
                    pcorr_df = df.partial_corr(x=i, y=j, covar=covar_features)
                    pcorrMatrix[i, j] = pcorrMatrix[j, i] = pcorr_df["r"].iloc[0]
                    pvalMatrix[i, j] = pvalMatrix[j, i] = pcorr_df["p-val"].iloc[0]
                except AssertionError:
                    pcorrMatrix[i, j] = pcorrMatrix[j, i] = np.nan
                    pvalMatrix[i, j] = pvalMatrix[j, i] = np.nan
                    hasNan = True

        if hasNan and np.isnan(pvalMatrix).sum() == (featuresCount**2 - featuresCount):
            try:
                self.partialCorrGeneralError.emit()
                pcorrMatrix = df.pcorr().to_numpy()
                pvalMatrix = np.full((featuresCount, featuresCount), np.nan)
            except np.linalg.LinAlgError as e:
                # self.partialCorrGeneralError.emit()
                pcorrMatrix = np.full((featuresCount, featuresCount), np.nan)
                pvalMatrix = np.full((featuresCount, featuresCount), np.nan)
        return pcorrMatrix, pvalMatrix
