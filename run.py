import os
import subprocess
import sys


if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "smartgb.settings")
    subprocess.run([sys.executable, "manage.py", "runserver"], check=False)
