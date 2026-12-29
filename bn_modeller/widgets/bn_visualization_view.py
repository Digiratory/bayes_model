import itertools as it

import networkx as nx
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from bn_modeller.bayesian_nets.graph_preparation import (
    DEFAULT_PVALUE_THRESHOLD,
    GraphPreparation,
    MissingEdge,
    find_missing_edges,
)
from bn_modeller.models import CorrelationSQLProxyModel, PairTableSQLProxyModel
from bn_modeller.utils.model_adapters import tablemodel_to_dataframe
from bn_modeller.widgets.extended_slider_widget import ExtendedSliderWidget

MAX_LISTED_PAIRS = 5


class BayesianNetCanvas(FigureCanvasQTAgg):
    def __init__(self, parent=None, width=12, height=12, dpi=100):
        self.fig = Figure(figsize=(width, height), dpi=dpi)
        super().__init__(self.fig)
        self.bn_ax = self.fig.add_subplot(1, 1, 1)

    def update_plot(self, graph: nx.Graph):
        self.bn_ax.clear()
        # self.bn_ax = self.fig.add_subplot(1, 1, 1)

        elarge = [(u, v) for (u, v, d) in graph.edges(data=True) if d["weight"] > 0.5]
        esmall = [(u, v) for (u, v, d) in graph.edges(data=True) if d["weight"] <= 0.5]

        pos = nx.drawing.nx_agraph.graphviz_layout(graph, prog="dot")

        # nodes
        nx.draw_networkx_nodes(graph, pos, node_size=15, ax=self.bn_ax)

        # edges
        # connectionstyle = [f"arc3,rad={r}" for r in it.accumulate([0.15] * 4)]
        connectionstyle = f"angle3,angleA=0, angleB=90"
        nx.draw_networkx_edges(
            graph,
            pos,
            edgelist=elarge,
            width=1,
            alpha=0.4,
            ax=self.bn_ax,
            connectionstyle=connectionstyle,
        )
        nx.draw_networkx_edges(
            graph,
            pos,
            edgelist=esmall,
            width=1,
            alpha=0.4,
            edge_color="b",
            style="dashed",
            ax=self.bn_ax,
            connectionstyle=connectionstyle,
        )

        # node labels
        nx.draw_networkx_labels(
            graph,
            pos,
            font_size=12,
            font_family="sans-serif",
            verticalalignment="bottom",
            ax=self.bn_ax,
        )

        # edge weight labels
        edge_labels: dict = nx.get_edge_attributes(graph, "weight")
        formatted_edge_labels = edge_labels.copy()

        for key in edge_labels.keys():
            formatted_edge_labels[key] = f"{edge_labels[key]:.2f}"

        nx.draw_networkx_edge_labels(
            graph,
            pos,
            formatted_edge_labels,
            font_size=12,
            connectionstyle=connectionstyle,
            ax=self.bn_ax,
        )
        self.fig.tight_layout(pad=3.0)
        self.draw()


class BayesianNetView(QSplitter):
    file_path_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.depModel: CorrelationSQLProxyModel = None
        self._init_ui()

    def _init_ui(self):
        self.setOrientation(Qt.Orientation.Vertical)
        # BN Plot
        bnPlotLayout = QVBoxLayout()

        self.bn_canvas = BayesianNetCanvas()
        self.toolbar = NavigationToolbar2QT(self.bn_canvas, self)
        bnPlotLayout.addWidget(self.toolbar)
        bnPlotLayout.addWidget(self.bn_canvas)
        bnPlotWidget = QWidget()
        bnPlotWidget.setLayout(bnPlotLayout)
        self.addWidget(bnPlotWidget)

        # BN Visualization Settings
        settingsWidget = QWidget()
        settingsLayout = QHBoxLayout()

        # Checkbox for filtering by p-value
        self.filterByPValueCheckBox = QCheckBox(self.tr("Filter by P-Value"))
        self.filterByPValueCheckBox.stateChanged.connect(self.drawBN)
        settingsLayout.addWidget(self.filterByPValueCheckBox)

        # Dropdown for selecting BN Correlation Type

        self.correlationTypeComboBox = QComboBox()
        self.correlationTypeComboBox.addItems(
            ["Pearson", "Spearman", "Partial Correlation"]
        )
        self.correlationTypeComboBox.currentIndexChanged.connect(self.drawBN)
        self.correlationTypeComboBox.setCurrentIndex(1)
        self.correlationTypeComboBoxMapping = [
            PairTableSQLProxyModel.PearsonCorrRole,
            PairTableSQLProxyModel.SpearmanCorrRole,
            CorrelationSQLProxyModel.PartialCorrRole,
        ]
        self.pvalueTypeComboBoxMapping = [
            PairTableSQLProxyModel.PearsonPValueRole,
            PairTableSQLProxyModel.SpearmanPValueRole,
            CorrelationSQLProxyModel.PartialPValueRole,
        ]
        settingsLayout.addWidget(self.correlationTypeComboBox)

        # Slider Widget for adjusting BN Visualization Threshold
        self.threadSliderWidget = ExtendedSliderWidget()
        self.threadSliderWidget.setRange(0, 1)
        self.threadSliderWidget.setValue(0.3)
        self.threadSliderWidget.setTrackMovements(False)
        self.threadSliderWidget.valueChanged.connect(self.drawBN)
        settingsLayout.addWidget(self.threadSliderWidget)

        # Button for synchronizing the dependency table with the graph
        self.updateDepTableButton = QPushButton(
            self.tr("Sync dependency table with graph")
        )
        self.updateDepTableButton.setToolTip(
            self.tr(
                "Uncheck the dependency-table cells whose edges are not presented in the "
                "current graph. Asks for confirmation; cannot be reverted."
            )
        )
        self.updateDepTableButton.clicked.connect(self.updateDepTable)
        self.updateDepTableButton.setEnabled(False)
        settingsLayout.addWidget(self.updateDepTableButton)
        settingsLayout.addStretch()

        settingsWidget.setLayout(settingsLayout)
        self.addWidget(settingsWidget)

        # Explanation Widgets
        self.explanationWidget = QLabel(
            self.tr(
                "Here you can work with a visualization of the Bayesian Network.\n"
                "Using the dropdown above you can select the type of correlation to be used for drawing the Bayesian Network. "
                "Also you can adjust the threshold for edge visibility using the slider above and see how it affects the network.\n"
                "The buttons in the toolbar allow you to interact with the plot, including zooming and saving the plot in numerous formats.\n"
                "The 'Sync dependency table with graph' button removes from the Dependency table the dependencies that are not shown in the current graph; "
                "it asks for confirmation and cannot be undone."
            )
        )
        self.addWidget(self.explanationWidget)

    def setModels(self, depModel: CorrelationSQLProxyModel):
        self.depModel = depModel
        # self.depModel.filterInvalidated.connect(self.drawBN)
        self.depModel.dataChanged.connect(self.drawBN)

        self.updateDepTableButton.setEnabled(True)
        self.drawBN()

    def buildGraph(self):
        """Build the dependency graph exactly as shown in the visualization tab.

        Shared by drawBN and the Prediction page so both always operate on
        the same network.

        Returns:
            tuple: (GraphPreparation, pd.DataFrame) - the prepared graph
            with cycles dropped and the correlation matrix it was built from.
        """
        corr_matrix = tablemodel_to_dataframe(
            self.depModel,
            role=self.correlationTypeComboBoxMapping[
                self.correlationTypeComboBox.currentIndex()
            ],
        )
        pvalue_matrix = None

        if self.filterByPValueCheckBox.isChecked():
            pvalue_matrix = tablemodel_to_dataframe(
                self.depModel,
                role=self.pvalueTypeComboBoxMapping[
                    self.correlationTypeComboBox.currentIndex()
                ],
            )

        linkTable = tablemodel_to_dataframe(
            self.depModel, role=Qt.ItemDataRole.CheckStateRole
        )
        graph = GraphPreparation(
            corr_matrix,
            linkTable,
            self.threadSliderWidget.value(),
            pvalue_matrix=pvalue_matrix,
            pvalue_threshold=DEFAULT_PVALUE_THRESHOLD,
        )

        graph.drop_cycle()
        return graph, corr_matrix

    @Slot()
    def updateDepTable(self):
        """Uncheck the dependency-table cells whose edges are not in the graph.

        Rebuilds the graph exactly as displayed, asks for confirmation with
        the full removal list, then removes every reported cell through the
        same setData path the dependency table's context menu uses.
        """
        if self.depModel is None:
            return
        self.drawBN()
        graph, _corr_matrix = self.buildGraph()
        missing = find_missing_edges(graph)

        if not missing:
            QMessageBox.information(
                self,
                self.tr("Sync dependency table with graph"),
                self.tr(
                    "The dependency table already matches the displayed graph.\n\n"
                    "No interconnection needs to be removed."
                ),
            )
            return

        text, detailedText = self.buildRemovalMessage(
            missing, graphIsEmpty=len(graph.getEdgeList()) == 0
        )
        confirmation = QMessageBox(
            QMessageBox.Icon.Warning,
            self.tr("Sync dependency table with graph"),
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            self,
        )
        confirmation.setDefaultButton(QMessageBox.StandardButton.No)
        confirmation.setDetailedText(detailedText)
        if confirmation.exec() != QMessageBox.StandardButton.Yes:
            return

        for edge in missing:
            self.depModel.setData(
                self.depModel.index(edge.row, edge.column),
                False,
                Qt.ItemDataRole.CheckStateRole,
            )

    def buildRemovalMessage(
        self, missing: list[MissingEdge], graphIsEmpty: bool
    ) -> tuple[str, str]:
        """Build the confirmation dialog texts for the planned removals.

        Args:
            missing (list[MissingEdge]): Cells planned for removal, in table order.
            graphIsEmpty (bool): True when the displayed graph has no edges.
        Returns:
            tuple: (text, detailedText) - the main dialog text, listing at most
            MAX_LISTED_PAIRS pairs, and the full pair list for the details.
        """
        pairs = [f"{edge.source} → {edge.target}" for edge in missing]
        lines = []
        if graphIsEmpty:
            lines.append(
                self.tr(
                    "The displayed graph has no edges, so ALL interconnections "
                    "between the selected features will be removed."
                )
            )
        lines.append(
            self.tr(
                "The following {count} interconnections between the selected "
                "features are not presented in the displayed graph and will be "
                "removed from the dependency table:"
            ).format(count=len(missing))
        )
        listedPairs = pairs[:MAX_LISTED_PAIRS]
        lines.extend(listedPairs)
        hiddenCount = len(pairs) - len(listedPairs)
        if hiddenCount > 0:
            lines.append(self.tr("… and {count} more").format(count=hiddenCount))
        lines.append("")
        lines.append(
            self.tr(
                "Edges are considered presented when their {correlationType} "
                "correlation passes the threshold {threshold:.2f}, the "
                "p-value filter is {pvalueFilter}, and the edge is not "
                "dropped to break a cycle in the displayed network."
            ).format(
                correlationType=self.correlationTypeComboBox.currentText(),
                threshold=self.threadSliderWidget.value(),
                pvalueFilter=(
                    self.tr("enabled")
                    if self.filterByPValueCheckBox.isChecked()
                    else self.tr("off")
                ),
            )
        )
        lines.append(
            self.tr(
                "This operation cannot be reverted: removed interconnections "
                "cannot be restored from within the application."
            )
        )
        return "\n".join(lines), "\n".join(pairs)

    @Slot()
    def drawBN(self):
        if self.depModel is None or not self.isVisible():
            return
        print("BayesianNetView.drawBN")

        graph, _corr_matrix = self.buildGraph()

        self.bn_canvas.update_plot(graph.getGraph())
        # import pickle
        # pickle.dump(self.graph, open('graph.txt', 'w'))
        # print(self.graph.G.nodes())

        # nx.write_adjlist(self.graph.renaming(), 'graph.txt')

    def showEvent(self, event):
        v = super().showEvent(event)
        self.drawBN()
        return v
