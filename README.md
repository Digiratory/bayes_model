![GitHub Release](https://img.shields.io/github/v/release/Digiratory/bayes_model?link=https%3A%2F%2Fgithub.com%2FDigiratory%2Fbayes_model%2Freleases)
![GitHub Issues or Pull Requests](https://img.shields.io/github/issues/Digiratory/bayes_model?link=https%3A%2F%2Fgithub.com%2FDigiratory%2Fbayes_model%2Fissues)
![GitHub Downloads (all assets, all releases)](https://img.shields.io/github/downloads/Digiratory/bayes_model/total?label=GitHub%20Downloads)
![PyPI - Downloads](https://img.shields.io/pypi/dm/bn_modeller?label=PyPI%20-%20Downloads&link=https%3A%2F%2Fpypi.org%2Fproject%2Fbn-modeller%2F)

<p align="center">
    <h1 align="center">BN Modeller</h1>
    <p align="center">An open-source application designed to facilitate feature dependency modeling and evaluation using Bayesian Networks.</p>
</p>

## User Guide

You can obtain user guides for BN Modeller application with the following link https://digiratory.github.io/bayes_model/. It covers various aspects of using BN Modeller, including data analysis workflows, best practices, and more.

## Instalation

### From sources

You can install this project from sources by cloning this repository and installing it using pip:

```bash
git clone https://github.com/Digiratory/bayes_model.git && cd bayes_model
pip install .
```

### Using PyPI

You can install this project using pip:

```bash
pip install bn_modeller
```

### Using executable file (windows only)

You can download the latest Windows executable from the [BN Modeller GitHub Releases page](https://github.com/Digiratory/bayes_model/releases).

### Graphviz

A Graphviz error could arise. To solve the problem install and add the Graphviz executables on your systems' PATH as follows:

<details>
<summary>
Windows
</summary>

1. Install windows package from: <https://graphviz.org/download/> (Linux and Mac instructions can be found here as well)
2. Install python graphviz package
3. Press the Windows key
4. Type in the search box: edit environment variables for your account
5. Select Path
6. Click Edit… button
7. Click New
8. Add 'bin' folder to User path in environment variables manager (e.g: C:\Program Files (x86)\Graphviz2.38\bin)
9. Add location dot.exe to System Path (e.g: C:\Program Files (x86)\Graphviz2.38\bin\dot.exe)
10. Click OK and OK again

Once have done that, restart your python IDE (if it is open). If this was running in a CMD prompt (e.g.
Anaconda Command prompt), restart this prompt as well to make sure the prompt finds the new
environment variables.

<https://pygraphviz.github.io/documentation/stable/install.html>

</details>

<details>
<summary>
Linux
</summary>

```bash
sudo apt-get update && sudo apt-get install graphviz graphviz-dev
```

</details>

## Launch Application

To launch the application installed with `pip`, run:

```bash
bn_modeller
```

If you have downloaded BN Modeller using the Windows executable, simply double-click the `bn_modeller.exe` file located in the directory.

## Example Works

The following publications used BN Modeller for feature dependency modeling:

- Khismatulina, I. M., Lisovskaya, S. A., German, Ya. E., Kravtsova, O. A., Sinitsa, A. M., Khalilullina, A. R., Illarionova, A. F., Bogachev, M. I., & Kayumov, A. R. (2026). Rosacea: identification of key disease factors and topical therapy with metronidazole. *Russian Journal of Clinical Dermatology and Venereology, 25*(1), 63. https://doi.org/10.17116/klinderma20262501163
- Khismatulina, I. M., Lisovskaya, S. A., German, Ya. E., Gusarova, E. S., Kravtsova, O. A., Bogachev, M. I., Sinitca, A. M., & Kayumov, A. R. (2026). Seborrheic dermatitis: Identification of key disease factors and treatment with a topical solution of betamethasone 0.05% + salicylic acid 2%. *Meditsinskiy Sovet = Medical Council*, (14), 174–182. https://doi.org/10.21518/ms2026-372
- Khismatulina, I. M., Lisovskaya, S. A., German, Ya. E., Kravtsova, O. A., Sinitca, A. M., Bogachev, M. I., & Kayumov, A. R. (2025). Revealing the key factors associated with acne development and treatment with a fixed combination adapalene + metronidazole. *Meditsinskiy Sovet = Medical Council*, (14), 125–135. https://doi.org/10.21518/ms2025-340

## Build

### Build Executable file for Windows

1. Install pyinstaller
2. Execute the following command:

```bash
pyinstaller bn_modeller.exe.spec
```

## Troubleshooting

### High storage utilization on Windows 10/11

This high storage utilization probably caused by WindowsSearch Engine. To mitigate the problem you should disable the indexing of content for .sqlite files as following.

1. Press Win to open Start Menu and type in Index.
2. Click on Indexing Options.
3. On this next screen, hit Advanced > (Tab) File Types. For extention `.sqlite` select "Index Properties Only".
