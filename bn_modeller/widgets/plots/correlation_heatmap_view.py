"""Correlation heatmap for the Dependency tab.

Renders the correlation matrix of the currently selected features with a
matrix selector (Spearman / Partial / Pearson). The colormap follows the
shared ``depTable/colormap`` setting, NaN cells are masked and drawn grey,
and the plot is refreshed only while the widget is visible (the tab widget
hides inactive pages).
"""

import numpy as np
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6.QtCore import Qt, QTimer, Slot
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from bn_modeller.models import CorrelationSQLProxyModel, PairTableSQLProxyModel
from bn_modeller.utils.correlation_colormap import (
    CORRELATION_COLORMAP_KEY,
    resolve_colormap,
)
from bn_modeller.utils.model_adapters import tablemodel_to_dataframe
from bn_modeller.utils.settings_service import SettingsService


class CorrelationHeatmapCanvas(FigureCanvasQTAgg):
    def __init__(self, parent=None, width=8, height=8, dpi=100):
        self.fig = Figure(figsize=(width, height), dpi=dpi)
        super().__init__(self.fig)
        self.ax = self.fig.add_subplot(1, 1, 1)
        self._colorbar = None
        # Coalesces the relayout work of interactive resizing; tight_layout
        # is too expensive to run for every intermediate resize event.
        self._relayoutTimer = QTimer(self)
        self._relayoutTimer.setSingleShot(True)
        self._relayoutTimer.setInterval(100)
        self._relayoutTimer.timeout.connect(self._relayout)
        # Kept for testability: references to what was last drawn.
        self.last_matrix = None
        self.last_labels = None
        self.last_title = None

    def _removeColorbar(self):
        """Drop the previous colorbar so redraws do not stack axes."""
        if self._colorbar is not None:
            self._colorbar.remove()
            self._colorbar = None

    def update_plot(self, matrix, labels, colormap, title):
        self._removeColorbar()
        self.ax.clear()
        # Masked (NaN) cells are rendered grey; with_extremes returns a
        # copy, keeping the global colormap definition untouched.
        cmap = colormap.with_extremes(bad="lightgrey")
        image = self.ax.imshow(matrix, cmap=cmap, vmin=-1, vmax=1)
        # imshow pins aspect to "equal", which keeps the plot a rigid
        # square no matter how the window is resized; fill the canvas
        # instead so the plot scales with the window.
        self.ax.set_aspect("auto")
        self._colorbar = self.fig.colorbar(image, ax=self.ax, label="Correlation")

        featureCount = len(labels)
        self.ax.set_xticks(range(featureCount))
        self.ax.set_xticklabels(labels, rotation=45, ha="right", rotation_mode="anchor")
        self.ax.set_yticks(range(featureCount))
        self.ax.set_yticklabels(labels)
        self.ax.set_title(title)

        self.last_matrix = matrix
        self.last_labels = list(labels)
        self.last_title = title

        self.fig.tight_layout()
        self.draw()

    def show_placeholder(self, message):
        self._removeColorbar()
        self.ax.clear()
        self.ax.set_xticks([])
        self.ax.set_yticks([])
        self.ax.text(
            0.5,
            0.5,
            message,
            horizontalalignment="center",
            verticalalignment="center",
            transform=self.ax.transAxes,
        )

        self.last_matrix = None
        self.last_labels = None
        self.last_title = None

        self.fig.tight_layout()
        self.draw()

    def _relayout(self):
        # The backend only syncs the figure size to the widget; re-run the
        # layout so the plot keeps using the whole canvas while resizing.
        self.fig.tight_layout()
        self.draw_idle()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayoutTimer.start()


class CorrelationHeatmapView(QWidget):
    matrixSelectorTitles = ["Spearman", "Partial", "Pearson"]
    matrixSelectorMapping = [
        PairTableSQLProxyModel.SpearmanCorrRole,
        CorrelationSQLProxyModel.PartialCorrRole,
        PairTableSQLProxyModel.PearsonCorrRole,
    ]
    matrixSelectorPlotTitles = [
        "Spearman rank correlation",
        "Partial correlation",
        "Pearson correlation",
    ]

    def __init__(self, parent: QWidget = None, f=Qt.WindowType()):
        super().__init__(parent, f)
        self.depModel: CorrelationSQLProxyModel = None
        self._correlationColormap = resolve_colormap(
            SettingsService.instance().get_value(
                CORRELATION_COLORMAP_KEY, value_type=str
            )
        )
        self._init_ui()
        SettingsService.instance().settingChanged.connect(self._onSettingChanged)

    def _init_ui(self):
        self.mainLayout = QVBoxLayout()

        controlsLayout = QHBoxLayout()
        controlsLayout.addWidget(QLabel(self.tr("Matrix:")))
        self.matrixComboBox = QComboBox()
        self.matrixComboBox.addItems(self.matrixSelectorTitles)
        self.matrixComboBox.currentIndexChanged.connect(self.refresh)
        controlsLayout.addWidget(self.matrixComboBox)
        controlsLayout.addStretch(1)
        self.mainLayout.addLayout(controlsLayout)

        self.mplCanvas = CorrelationHeatmapCanvas()
        self.toolbar = NavigationToolbar2QT(self.mplCanvas, self)
        self.mainLayout.addWidget(self.toolbar)
        self.mainLayout.addWidget(self.mplCanvas)

        self.setLayout(self.mainLayout)

    def setModel(self, depModel: CorrelationSQLProxyModel):
        if self.depModel is not None:
            self.depModel.featuresInvalidated.disconnect(self.refresh)
        self.depModel = depModel
        if self.depModel is not None:
            self.depModel.featuresInvalidated.connect(self.refresh)
        self.refresh()

    @Slot(str, object)
    def _onSettingChanged(self, key: str, value):
        """Re-resolve the colormap when the correlation colormap setting changes."""
        if key != CORRELATION_COLORMAP_KEY:
            return
        self._correlationColormap = resolve_colormap(value)
        self.refresh()

    @Slot()
    def refresh(self):
        if self.depModel is None or not self.isVisible():
            return

        featureCount = self.depModel.rowCount()
        if featureCount == 0:
            self.mplCanvas.show_placeholder(
                self.tr("Select features to see the correlation heatmap.")
            )
            return

        selectionIndex = self.matrixComboBox.currentIndex()
        role = self.matrixSelectorMapping[selectionIndex]

        # One samples query instead of one per pair; the matrix read below
        # then hits per-pair caches. Only the selected role's coefficients
        # are warmed, and the Partial role needs no per-pair caches at all.
        self.depModel.warmPairCorrelationCaches(role)
        matrix_pd = tablemodel_to_dataframe(self.depModel, role=role)
        matrix = np.ma.masked_invalid(matrix_pd.to_numpy(dtype=float))
        labels = [
            self.depModel.headerData(c, Qt.Orientation.Horizontal)
            for c in range(self.depModel.columnCount())
        ]

        self.mplCanvas.update_plot(
            matrix,
            labels,
            self._correlationColormap,
            self.tr(self.matrixSelectorPlotTitles[selectionIndex]),
        )

    def showEvent(self, event):
        v = super().showEvent(event)
        self.refresh()
        return v
