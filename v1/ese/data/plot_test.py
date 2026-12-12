import os

import pandas as pd
import pytest

from .plot import plot


class _FakeAxes:
    def __init__(self):
        self.plots = []
        self.titles = []
        self.off_calls = 0

    def plot(self, x, y):
        self.plots.append((list(x), list(y)))

    def set_title(self, title):
        self.titles.append(title)

    def axis(self, mode):
        self.off_calls += 1
        assert mode == "off"


class _FakeAxesArray:
    def __init__(self, items):
        self._items = items

    def flatten(self):
        return self._items


class _FakeFig:
    def __init__(self, axes):
        self.axes = axes
        self.tight_layout_calls = 0
        self.saved_to = None

    def tight_layout(self):
        self.tight_layout_calls += 1

    def savefig(self, path):
        self.saved_to = path


class _FakePlt:
    def __init__(self):
        self.figs = []
        self.closed = []

    def subplots(self, nrows, ncols, figsize=None):
        self.nrows = nrows
        self.ncols = ncols
        self.figsize = figsize
        if nrows * ncols == 1:
            axes = _FakeAxes()
            self.axes = axes
            self.figs.append(_FakeFig([axes]))
            return self.figs[-1], axes
        axes = [_FakeAxes() for _ in range(nrows * ncols)]
        self.axes = _FakeAxesArray(axes)
        self.figs.append(_FakeFig(axes))
        return self.figs[-1], self.axes

    def close(self, fig):
        self.closed.append(fig)


@pytest.fixture
def results_csv(tmp_path):
    def _write(rows, name="results.csv"):
        path = tmp_path / name
        pd.DataFrame(rows).to_csv(path, index=False)
        return str(path)

    return _write


def _default_rows(n=3):
    return [
        {
            "tick": t,
            "gini": t * 0.1,
            "unemployment": t * 0.05,
            "engel": 0.5,
            "active_firms": 10 - t,
        }
        for t in range(n)
    ]


class TestPlotRendering:
    def test_renders_png_with_default_fields(self, results_csv, tmp_path):
        plt = _FakePlt()
        path = results_csv(_default_rows())
        output_dir = str(tmp_path)

        png = plot(plt, path, output_dir=output_dir, prefix="town")

        assert png == os.path.join(output_dir, "town_results.png")
        fig = plt.figs[0]
        assert fig.saved_to == png
        assert fig.tight_layout_calls == 1
        assert plt.closed == [fig]
        assert plt.nrows == 2
        assert plt.ncols == 2

        axes = [a for a in fig.axes if a.plots]
        assert len(axes) == 4
        assert [a.titles[0] for a in axes] == [
            "Gini",
            "Unemployment",
            "Engel",
            "Active Firms",
        ]

    def test_derives_path_from_output_dir_and_prefix(self, results_csv, tmp_path):
        plt = _FakePlt()
        results_csv(_default_rows(), name="town_results.csv")
        output_dir = str(tmp_path)

        png = plot(plt, "", output_dir=output_dir, prefix="town")

        assert png == os.path.join(output_dir, "town_results.png")

    def test_single_field_uses_single_axes(self, results_csv, tmp_path):
        plt = _FakePlt()
        path = results_csv(_default_rows())

        plot(plt, path, output_dir=str(tmp_path), plot_fields=[("gini", "Gini")])

        assert plt.nrows == 1
        assert plt.ncols == 1
        fig = plt.figs[0]
        assert len(fig.axes) == 1
        assert fig.axes[0].titles == ["Gini"]

    def test_custom_plot_fields(self, results_csv, tmp_path):
        plt = _FakePlt()
        rows = _default_rows()
        rows[0]["foo"] = 1.0
        path = results_csv(rows)

        plot(plt, path, output_dir=str(tmp_path), plot_fields=[("foo", "Foo")])

        axes = [a for a in plt.figs[0].axes if a.plots]
        assert len(axes) == 1
        assert axes[0].titles == ["Foo"]


class TestPlotValidation:
    def test_raises_when_no_path_and_no_results_file(self, tmp_path):
        with pytest.raises(ValueError, match="no path given"):
            plot(_FakePlt(), output_dir=str(tmp_path), prefix="nope")

    def test_uses_caller_plt_without_lazy_import(self, results_csv, tmp_path):
        path = results_csv(_default_rows())

        class _NoSubplots:
            pass

        with pytest.raises(AttributeError):
            plot(_NoSubplots(), path, output_dir=str(tmp_path))

    def test_raises_when_missing_tick_column(self, results_csv, tmp_path):
        path = results_csv([{"gini": 0.1, "unemployment": 0.2}])
        with pytest.raises(ValueError, match="no 'tick' column"):
            plot(_FakePlt(), path, output_dir=str(tmp_path))

    def test_raises_when_no_visible_fields(self, results_csv, tmp_path):
        path = results_csv([{"tick": 0, "foo": 1.0}])
        with pytest.raises(ValueError, match="available columns: foo"):
            plot(_FakePlt(), path, output_dir=str(tmp_path))
