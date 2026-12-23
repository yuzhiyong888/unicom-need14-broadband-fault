"""Start the offline demo without saving a first-run email preference."""
import os
import sys
from pathlib import Path

from streamlit.runtime import credentials
from streamlit.web import cli


def main():
    os.chdir(Path(__file__).resolve().parent)
    # Streamlit 1.69.0 accepts a blank email. Keep this choice in this process only.
    credentials.Credentials.get_current().activation = credentials._verify_email("")
    sys.argv[:1] = ["streamlit", "run", "charts_demo.py"]
    return cli.main()


if __name__ == "__main__":
    sys.exit(main())
