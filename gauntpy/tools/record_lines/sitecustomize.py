"""Python runs this at start-up in every process ``check_all.py`` starts for a full run, pool workers included.

``check_all.py`` puts this directory on ``PYTHONPATH`` and names the output directory; see
``tools/python_coverage.py``.
"""

import os

if os.environ.get("GAUNTPY_LINE_COVERAGE"):
    import python_coverage

    python_coverage.record_process(os.environ["GAUNTPY_LINE_COVERAGE"])
