---
title: Data Analysis Workflow
parent: User Guide - Welcome!
nav_order: 1
---

# Data Analysis Workflow

After loading your data into BN Modeller, you can proceed with data analysis and model building. This section outlines the steps involved in this process.

## Step 1: Evaluating Variable Correlations

Before proceeding to model building, it's important to evaluate the correlations between variables. This helps you understand how different variables interact and can guide the selection of relevant variables for the model.

![Evaluating Variable Correlations](/bayes_model/assets/img/Diagrams-Usage-Workflow-1.png)

The figure above shows an example of the Pair-wise Correlation Evaluation page. This page provides a visual assessment of the relationships between your variables.

**Area #1** contains a checkbox list for selecting which variables to include in the evaluation. You can select multiple variables by checking their corresponding boxes. This allows you to focus on specific relationships without cluttering the view with unnecessary data. **Note:** this selection does not affect the actual data used in the analysis; it only controls which variables are displayed on this page.

**Area #2** displays a grid of pair-plots. Each plot shows the relationship between two variables using scatter plots. This allows you to visually identify potential dependencies. The screenshot above illustrates an example of this view. Each small dot represents a single data point for the two variables being compared. The plots on the diagonal are histograms showing the distribution of each variable.

You can return to this page at any time by clicking the corresponding tab in the application.

## Step 2: Selecting Relevant Variables and Their Relationships

After evaluating the correlations, you may want to select a subset of variables that are most relevant for your analysis. This is performed in the "Bayesian Network -> Dependencies" tab.

![Selecting Relevant Variables and Their Relationships](/bayes_model/assets/img/Diagrams-Usage-Workflow-2.png)

The figure above shows the window where you can select which variables are relevant for your analysis. You can also see a list of all available variables and their relationships with other variables.

The selection process involves checking the boxes next to the variable names in the list on the left-hand side of the screen (**Area #3**). Once you have selected your relevant variables, the table on the right-hand side (**Area #4**) will update to show only the relationships between the selected variables.

Dependencies are defined by the expert using checkboxes in the right-hand side table (**Area #4**). These dependencies are then used to construct the Bayesian Network structure. The selected checkboxes represent the conditional probabilities that the variable in the column is dependent on the variable in the row.

The right-hand side contains two sub-tabs:

- **Dependency table** — the grid described above.
- **Heatmap** — a color-coded correlation matrix of the currently selected variables. Rows and columns follow the same order as the dependency table, undefined correlations (for example for constant features or features without jointly observed samples) are shown in grey, and an empty selection shows a placeholder instead of a plot.

Above the heatmap, the **Matrix** selector chooses which correlation matrix is displayed: **Spearman**, **Partial** or **Pearson**. The heatmap uses the same colormap as the dependency table, configured by the `depTable/colormap` setting (default `coolwarm`; invalid names fall back to the default). The toolbar below the plot allows zooming and saving the figure in various formats.

## Step 3: Constructing the Bayesian Network Structure

After selecting the relevant variables and their relationships, you can proceed to construct the Bayesian Network structure. This step involves creating a graphical representation of the dependencies between the selected variables. The graphical representation helps in understanding the conditional probabilities and how they affect each other.

![Constructing the Bayesian Network Structure](/bayes_model/assets/img/Diagrams-Usage-Workflow-3.png)

To construct the Bayesian Network structure, open the **Bayesian Network -> Visualization** tab. Here, you will see a canvas (**Area #5**) with Bayesian Network nodes and edges.

Using the tools in **Area #6**, you can select the type of correlation matrix used to evaluate the variables' correlation. You can also adjust the threshold for the correlation matrix to filter out weak correlations. The visualization will update automatically based on your selection.

After adjusting the visualization settings, you can prune the dependency table back in line with the displayed graph using the **Sync dependency table with graph** button in **Area #6**. It unchecks every cell of the currently selected features whose directed edge is not shown in the graph. A confirmation dialog lists the affected interconnections (the complete list is shown under 'Show Details') and warns that the operation is unrevertable — removed dependencies cannot be restored from within the application. If the graph has no edges at all, the dialog explicitly warns that all interconnections between the selected features will be removed. When the dependency table already matches the displayed graph, the button only informs you that there is nothing to remove.

Once you have constructed the Bayesian Network structure, you can save it as a file or export it for further analysis.
