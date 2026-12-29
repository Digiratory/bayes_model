"""Tests for find_missing_edges in bn_modeller.bayesian_nets.graph_preparation."""

import pandas as pd
import pytest
from PySide6.QtCore import Qt

from bn_modeller.bayesian_nets.graph_preparation import (
    DEFAULT_PVALUE_THRESHOLD,
    GraphPreparation,
    MissingEdge,
    find_missing_edges,
)


def _corr_frame(names, values):
    """Symmetric correlation frame; *values* maps (name, name) to weight."""
    matrix = pd.DataFrame(0.0, index=names, columns=names)
    for (first, second), weight in values.items():
        matrix.loc[first, second] = weight
        matrix.loc[second, first] = weight
    return matrix


def _connection_frame(names, checked):
    """Link table with Qt.CheckState values; *checked* holds (row, col)."""
    return pd.DataFrame(
        [
            [
                Qt.CheckState.Checked if (r, c) in checked else Qt.CheckState.Unchecked
                for c in range(len(names))
            ]
            for r in range(len(names))
        ],
        index=names,
        columns=names,
    )


def _pvalue_frame(names, values):
    """P-value frame with small defaults; *values* overrides symmetric cells."""
    matrix = pd.DataFrame(0.01, index=names, columns=names)
    for (first, second), pvalue in values.items():
        matrix.loc[first, second] = pvalue
        matrix.loc[second, first] = pvalue
    return matrix


def _prepare(corr, connection, threshold, pvalue=None):
    graph = GraphPreparation(
        corr,
        connection,
        threshold,
        pvalue_matrix=pvalue,
        pvalue_threshold=DEFAULT_PVALUE_THRESHOLD,
    )
    graph.drop_cycle()
    return graph


def test_kept_edge_not_listed_and_unchecked_never_listed():
    names = ["A", "B", "C"]
    corr = _corr_frame(names, {("A", "B"): 0.9, ("A", "C"): 0.9})
    connection = _connection_frame(names, {(0, 1)})

    graph = _prepare(corr, connection, threshold=0.7)

    assert set(graph.G.edges) == {(0, 1)}
    assert find_missing_edges(graph) == []


def test_threshold_dropped_edge_is_listed():
    names = ["A", "B", "C"]
    corr = _corr_frame(names, {("A", "B"): 0.9, ("B", "C"): 0.5, ("A", "C"): 0.9})
    connection = _connection_frame(names, {(0, 1), (1, 2)})

    graph = _prepare(corr, connection, threshold=0.7)

    assert find_missing_edges(graph) == [MissingEdge(1, 2, "B", "C")]


def test_pvalue_filtered_edge_is_listed():
    names = ["A", "B"]
    corr = _corr_frame(names, {("A", "B"): 0.9})
    connection = _connection_frame(names, {(0, 1)})
    pvalue = _pvalue_frame(names, {("A", "B"): 0.06})

    graph = _prepare(corr, connection, threshold=0.3, pvalue=pvalue)

    assert set(graph.G.edges) == set()
    assert find_missing_edges(graph) == [MissingEdge(0, 1, "A", "B")]


def test_pvalue_passing_edge_is_not_listed():
    names = ["A", "B", "C"]
    corr = _corr_frame(names, {("A", "B"): 0.9, ("A", "C"): 0.8})
    connection = _connection_frame(names, {(0, 1), (0, 2)})
    pvalue = _pvalue_frame(names, {("A", "B"): 0.06, ("A", "C"): 0.01})

    graph = _prepare(corr, connection, threshold=0.3, pvalue=pvalue)

    # Only the p-value filtered cell is reported; the passing neighbor and
    # the unchecked cells are not.
    assert set(graph.G.edges) == {(0, 2)}
    assert find_missing_edges(graph) == [MissingEdge(0, 1, "A", "B")]


def test_direction_is_strict_on_tied_two_cycle():
    names = ["A", "B"]
    corr = _corr_frame(names, {("A", "B"): 0.9})
    connection = _connection_frame(names, {(0, 1), (1, 0)})

    graph = _prepare(corr, connection, threshold=0.3)
    missing = find_missing_edges(graph)

    # drop_cycle keeps one direction on the weight tie; exactly the removed
    # direction is reported and it is absent from the graph.
    assert len(missing) == 1
    assert (missing[0].row, missing[0].column) not in set(graph.G.edges)
    assert len(set(graph.G.edges)) == 1


def test_cycle_drop_no_tie_reports_only_cycle_edge():
    names = ["A", "B", "C"]
    corr = _corr_frame(names, {("A", "B"): 0.9, ("B", "C"): 0.8, ("C", "A"): 0.5})
    connection = _connection_frame(names, {(0, 1), (1, 2), (2, 0)})

    graph = _prepare(corr, connection, threshold=0.3)

    assert set(graph.G.edges) == {(0, 1), (1, 2)}
    assert find_missing_edges(graph) == [MissingEdge(2, 0, "C", "A")]


def test_checked_diagonal_is_listed():
    names = ["A"]
    corr = pd.DataFrame(1.0, index=names, columns=names)
    connection = _connection_frame(names, {(0, 0)})

    graph = _prepare(corr, connection, threshold=0.3)

    # The self-loop never survives drop_cycle, so the cell is reported.
    assert set(graph.G.edges) == set()
    assert find_missing_edges(graph) == [MissingEdge(0, 0, "A", "A")]


def test_idempotent_after_unchecking_reported_cells():
    names = ["A", "B", "C"]
    corr = _corr_frame(names, {("A", "B"): 0.9, ("B", "C"): 0.5, ("C", "A"): 0.4})
    connection = _connection_frame(names, {(0, 1), (1, 2), (2, 0)})
    threshold = 0.7

    graph = _prepare(corr, connection, threshold)
    missing = find_missing_edges(graph)
    assert missing

    for edge in missing:
        connection.iat[edge.row, edge.column] = Qt.CheckState.Unchecked
    rebuilt = _prepare(corr, connection, threshold)

    assert find_missing_edges(rebuilt) == []
