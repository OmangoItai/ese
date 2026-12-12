import os

import pandas as pd

DEFAULT_PLOT_FIELDS = [
    ("gini", "Gini"),
    ("unemployment", "Unemployment"),
    ("engel", "Engel"),
    ("active_firms", "Active Firms"),
]


def plot(
    plt,
    path: str = "",
    output_dir: str = ".",
    prefix: str = "ese",
    plot_fields: list[tuple[str, str]] | None = None,
) -> str:
    """Render a results CSV produced by ``Engine.save`` into a PNG chart.

    ``plt`` is your own ``matplotlib.pyplot``: you import it and install
    matplotlib yourself. It is used as-is (no backend switching).

    Returns the path of the generated PNG file.
    """
    if not path:
        path = os.path.join(output_dir, f"{prefix}_results.csv")
        if not os.path.exists(path):
            raise ValueError(
                f"no path given and no results file at {path}; "
                "pass path= explicitly or run Engine.save first"
            )

    df = pd.read_csv(path)
    if "tick" not in df.columns:
        raise ValueError(f"results file {path} has no 'tick' column")

    fields = plot_fields or DEFAULT_PLOT_FIELDS
    visible = [(col, title) for col, title in fields if col in df.columns]

    if not visible:
        available = ", ".join(sorted(df.columns))
        raise ValueError(
            f"none of the plot fields {[c for c, _ in fields]} are present; "
            f"available columns: {available}"
        )

    n = len(visible)
    cols = min(2, n)
    rows = (n + cols - 1) // cols
    fig, axes = plt.subplots(rows, cols, figsize=(6 * cols, 5 * rows))
    if rows * cols == 1:
        axes = [axes]
    else:
        axes = axes.flatten()

    for i, (col, title) in enumerate(visible):
        axes[i].plot(df["tick"], df[col])
        axes[i].set_title(title)

    for j in range(len(visible), len(axes)):
        axes[j].axis("off")

    fig.tight_layout()
    png_path = os.path.join(output_dir, f"{prefix}_results.png")
    fig.savefig(png_path)
    plt.close(fig)
    return png_path
