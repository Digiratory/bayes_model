"""Tests for the Update dep table button in bn_modeller.widgets.bn_visualization_view."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtSql import QSqlQuery
from PySide6.QtWidgets import QMessageBox

from bn_modeller.bayesian_nets.graph_preparation import MissingEdge
from bn_modeller.widgets import bn_visualization_view
from bn_modeller.widgets.bn_visualization_view import BayesianNetCanvas, BayesianNetView


class StubMessageBox:
    """Recording stand-in for the module-level QMessageBox name in the view.

    Reuses the real enums so flag arithmetic (``Yes | No``) keeps working;
    tests drive the answer through :attr:`answer` and inspect
    :attr:`calls` / :attr:`last_box`.
    """

    Icon = QMessageBox.Icon
    StandardButton = QMessageBox.StandardButton

    answer = QMessageBox.StandardButton.Yes
    calls = []
    last_box = None

    def __init__(self, icon, title, text, buttons, parent=None):
        StubMessageBox.calls.append(("confirm", title, text))
        StubMessageBox.last_box = self
        self.text = text
        self.detailed_text = None
        self.default_button = None

    def setDetailedText(self, text):
        self.detailed_text = text

    def setDefaultButton(self, button):
        self.default_button = button

    def exec(self):
        return StubMessageBox.answer

    @classmethod
    def information(cls, parent, title, text, *args):
        cls.calls.append(("information", title, text))
        return cls.answer


@pytest.fixture(autouse=True)
def _bypass_graphviz_and_dialogs(monkeypatch):
    """No native Graphviz and no modal dialogs inside the tests."""
    monkeypatch.setattr(BayesianNetCanvas, "update_plot", lambda self, graph: None)
    monkeypatch.setattr(bn_visualization_view, "QMessageBox", StubMessageBox)
    StubMessageBox.calls = []
    StubMessageBox.last_box = None
    StubMessageBox.answer = QMessageBox.StandardButton.Yes
    yield


def _make_visible_view(qtbot, correlation_model):
    view = BayesianNetView()
    qtbot.addWidget(view)
    view.show()
    view.setModels(correlation_model)
    return view


def _set_link(correlation_model, row, col, checked=True):
    assert correlation_model.setData(
        correlation_model.index(row, col), checked, Qt.ItemDataRole.CheckStateRole
    )


def _link_state(correlation_model, row, col):
    return correlation_model.data(
        correlation_model.index(row, col), Qt.ItemDataRole.CheckStateRole
    )


def _dependency_row_count(db):
    query = QSqlQuery(db)
    assert query.exec("SELECT COUNT(*) FROM feature_dependency")
    query.next()
    return query.value(0)


def test_button_disabled_until_models_set(qtbot):
    view = BayesianNetView()
    qtbot.addWidget(view)

    assert not view.updateDepTableButton.isEnabled()
    # Without a model the slot must not touch the dialogs.
    view.updateDepTable()
    assert StubMessageBox.calls == []


def test_button_enabled_after_set_models(qtbot, correlation_chain):
    _, _, _, _, correlation_model = correlation_chain

    view = _make_visible_view(qtbot, correlation_model)

    assert view.updateDepTableButton.isEnabled()


def test_confirm_removes_listed_cells(qtbot, correlation_chain, project_db):
    _, _, _, _, correlation_model = correlation_chain
    view = _make_visible_view(qtbot, correlation_model)

    _set_link(correlation_model, 0, 1)  # A → B: |corr| = 1, presented
    _set_link(correlation_model, 2, 1)  # C → B: |corr| = 1, presented
    _set_link(correlation_model, 0, 3)  # A → D: NaN corr, missing
    _set_link(correlation_model, 3, 0)  # D → A: NaN corr, missing
    assert _dependency_row_count(project_db) == 4

    StubMessageBox.answer = QMessageBox.StandardButton.Yes
    view.updateDepTable()

    assert len(StubMessageBox.calls) == 1
    kind, title, text = StubMessageBox.calls[0]
    assert kind == "confirm"
    assert title == "Sync dependency table with graph"
    assert "A → D" in text
    assert "D → A" in text

    assert _link_state(correlation_model, 0, 3) == Qt.CheckState.Unchecked
    assert _link_state(correlation_model, 3, 0) == Qt.CheckState.Unchecked
    assert _link_state(correlation_model, 0, 1) == Qt.CheckState.Checked
    assert _link_state(correlation_model, 2, 1) == Qt.CheckState.Checked
    assert _dependency_row_count(project_db) == 2


def test_dialog_defaults_to_no_and_lists_details(qtbot, correlation_chain, project_db):
    _, _, _, _, correlation_model = correlation_chain
    view = _make_visible_view(qtbot, correlation_model)

    _set_link(correlation_model, 0, 3)  # A → D: missing

    StubMessageBox.answer = QMessageBox.StandardButton.No
    view.updateDepTable()

    box = StubMessageBox.last_box
    assert box is not None
    assert box.default_button == QMessageBox.StandardButton.No
    assert "A → D" in box.detailed_text
    assert _dependency_row_count(project_db) == 1
    assert _link_state(correlation_model, 0, 3) == Qt.CheckState.Checked


def test_cancel_changes_nothing(qtbot, correlation_chain, project_db):
    _, _, _, _, correlation_model = correlation_chain
    view = _make_visible_view(qtbot, correlation_model)

    _set_link(correlation_model, 0, 1)  # presented
    _set_link(correlation_model, 0, 3)  # missing
    _set_link(correlation_model, 3, 0)  # missing

    StubMessageBox.answer = QMessageBox.StandardButton.No
    view.updateDepTable()

    assert _dependency_row_count(project_db) == 3
    assert _link_state(correlation_model, 0, 3) == Qt.CheckState.Checked
    assert _link_state(correlation_model, 3, 0) == Qt.CheckState.Checked
    assert _link_state(correlation_model, 0, 1) == Qt.CheckState.Checked


def test_in_sync_shows_information_without_writes(qtbot, correlation_chain, project_db):
    _, _, _, _, correlation_model = correlation_chain
    view = _make_visible_view(qtbot, correlation_model)

    _set_link(correlation_model, 0, 1)  # the only edge, presented

    StubMessageBox.answer = QMessageBox.StandardButton.Yes
    view.updateDepTable()

    assert len(StubMessageBox.calls) == 1
    kind, title, text = StubMessageBox.calls[0]
    assert kind == "information"
    assert title == "Sync dependency table with graph"
    assert "already matches" in text
    assert _dependency_row_count(project_db) == 1


def test_deselected_feature_cell_survives(qtbot, correlation_chain, project_db):
    _, _, _, checkable_model, correlation_model = correlation_chain
    view = _make_visible_view(qtbot, correlation_model)

    _set_link(correlation_model, 0, 1)  # A → B: presented
    _set_link(correlation_model, 2, 3)  # C → D: NaN corr, missing while D is shown

    # Deselect D in the feature selector; its checked cell leaves the table.
    assert checkable_model.setData(
        checkable_model.index(3, 0), False, Qt.ItemDataRole.CheckStateRole
    )

    StubMessageBox.answer = QMessageBox.StandardButton.Yes
    view.updateDepTable()

    # Nothing visible to remove: information, no writes.
    assert len(StubMessageBox.calls) == 1
    assert StubMessageBox.calls[0][0] == "information"
    assert _dependency_row_count(project_db) == 2


def test_empty_graph_warns_and_removes_all_checked_cells(
    qtbot, correlation_chain, project_db
):
    _, _, _, _, correlation_model = correlation_chain
    view = _make_visible_view(qtbot, correlation_model)

    _set_link(correlation_model, 0, 1)
    _set_link(correlation_model, 2, 1)
    # Threshold 1.0 drops every edge from the displayed graph.
    view.threadSliderWidget.setValue(1.0)

    StubMessageBox.answer = QMessageBox.StandardButton.Yes
    view.updateDepTable()

    kind, _title, text = StubMessageBox.calls[0]
    assert kind == "confirm"
    assert "ALL interconnections" in text
    assert _dependency_row_count(project_db) == 0
    assert _link_state(correlation_model, 0, 1) == Qt.CheckState.Unchecked
    assert _link_state(correlation_model, 2, 1) == Qt.CheckState.Unchecked


def test_build_removal_message_lists_pairs_settings_and_warning(
    qtbot, correlation_chain
):
    _, _, _, _, correlation_model = correlation_chain
    view = _make_visible_view(qtbot, correlation_model)
    missing = [MissingEdge(0, 2, "A", "C"), MissingEdge(1, 2, "B", "C")]

    text, detailed = view.buildRemovalMessage(missing, graphIsEmpty=False)

    assert "2 interconnections" in text
    assert "A → C" in text
    assert "B → C" in text
    # Default view state: Spearman, threshold 0.3, p-value filter off.
    assert "Spearman" in text
    assert "0.30" in text
    assert "off" in text
    assert "break a cycle" in text
    assert "cannot be reverted" in text
    assert "ALL interconnections" not in text
    assert detailed == "A → C\nB → C"

    view.filterByPValueCheckBox.setChecked(True)
    text, _detailed = view.buildRemovalMessage(missing, graphIsEmpty=False)
    assert "enabled" in text

    text, _detailed = view.buildRemovalMessage(missing, graphIsEmpty=True)
    assert "ALL interconnections" in text


def test_build_removal_message_truncates_long_list(qtbot, correlation_chain):
    _, _, _, _, correlation_model = correlation_chain
    view = _make_visible_view(qtbot, correlation_model)
    cap = bn_visualization_view.MAX_LISTED_PAIRS
    missing = [MissingEdge(i, i + 1, f"row{i}", f"col{i}") for i in range(cap + 5)]

    text, detailed = view.buildRemovalMessage(missing, graphIsEmpty=False)

    assert text.count("→") == cap
    assert "… and 5 more" in text
    assert detailed.count("→") == cap + 5
    assert f"row{cap + 4} → col{cap + 4}" in detailed
    assert "… and 5 more" not in detailed


def test_apply_is_idempotent(qtbot, correlation_chain, project_db):
    _, _, _, _, correlation_model = correlation_chain
    view = _make_visible_view(qtbot, correlation_model)

    _set_link(correlation_model, 0, 1)
    _set_link(correlation_model, 0, 3)

    StubMessageBox.answer = QMessageBox.StandardButton.Yes
    view.updateDepTable()
    assert StubMessageBox.calls[0][0] == "confirm"
    StubMessageBox.calls = []

    # Second run: table now matches the displayed graph.
    view.updateDepTable()
    assert len(StubMessageBox.calls) == 1
    assert StubMessageBox.calls[0][0] == "information"
    assert _dependency_row_count(project_db) == 1
