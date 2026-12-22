# PythonAnywhere Developer Admin bridge files

These files are prepared for the existing Flask app but are **not deployed**.

1. Download and verify a backup of `/home/HasanJaylovov/mysite/qarzfy_admin.db`.
2. Upload `add_external_ref_column.py` and `qarzfy_internal_api.py` into the
   existing `mysite/pythonanywhere/` directory.
3. Run the additive migration script once from PythonAnywhere Bash. Verify the
   success message and retain the backup.
4. In the existing `flask_app.py`, after `app = Flask(__name__)` and after
   the WSGI-provided environment variables are loaded, register the blueprint:

   ```python
   from pythonanywhere.qarzfy_internal_api import create_internal_api

   app.register_blueprint(
       create_internal_api(
           DB_PATH,
           os.environ.get("QARZFY_INTERNAL_API_TOKEN", ""),
       )
   )
   ```

   The import must resolve from the `mysite` project root. Add an empty
   `pythonanywhere/__init__.py` file if required by the deployment layout.
5. Reload only after reviewing the backup, migration result, and code diff.

The bridge endpoints expose only a minimal store identifier or subscription
state. They do not expose the Developer Admin login, password, card settings,
Telegram token, chat history, or SQLite file.

Do not deploy this bridge until the staged Render client and PythonAnywhere
route contract have been reviewed together.
