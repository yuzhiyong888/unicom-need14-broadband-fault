"""Start the offline demo without saving a first-run email preference."""
import os
import sys
from pathlib import Path

from streamlit.runtime import credentials
from streamlit.web import bootstrap, cli


def main():
    os.chdir(Path(__file__).resolve().parent)
    os.environ["RADAR_START_IMPORT"] = "1"
    # Streamlit 1.69.0 accepts a blank email. Keep this choice in this process only.
    credentials.Credentials.get_current().activation = credentials._verify_email("")
    # A portable demo should never update user-level Streamlit skills on startup.
    if hasattr(bootstrap, "_update_global_skills_in_background"):
        bootstrap._update_global_skills_in_background = lambda: None
    sys.argv[:1] = ["streamlit", "run", "charts_demo.py"]
    return cli.main()


if __name__ == "__main__":
    sys.exit(main())
