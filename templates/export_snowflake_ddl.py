"""
export_snowflake_ddl.py

Exports DDL for every object in a Snowflake database (all schemas) into
organized .sql files on disk. Covers:

    - Tables
    - Views
    - Materialized Views
    - Stored Procedures
    - User-Defined Functions (UDFs)
    - Sequences
    - File Formats
    - Stages
    - Streams
    - Tasks

Output layout:

    ddl_export/
        <DATABASE>/
            <SCHEMA>/
                tables/<table_name>.sql
                views/<view_name>.sql
                materialized_views/<mv_name>.sql
                procedures/<proc_name>.sql
                functions/<func_name>.sql
                sequences/<seq_name>.sql
                file_formats/<ff_name>.sql
                stages/<stage_name>.sql        <- reconstructed (see note below)
                streams/<stream_name>.sql
                tasks/<task_name>.sql
        _errors.log            <- any objects that failed to export
        _summary.txt           <- counts per object type

NOTE ON STAGES: Snowflake's GET_DDL function does not support the STAGE
object type (confirmed limitation, not a bug in this script). Stage "DDL"
here is instead reconstructed from SHOW STAGES + DESCRIBE STAGE output.
It captures URL, storage integration, comment, and non-default file
format/copy option settings, but CANNOT recover storage credentials
(AWS keys, SAS tokens, etc.) since Snowflake never exposes those back out
through any interface. Review each generated stage file before reuse.

Requires:
    pip install snowflake-connector-python cryptography --break-system-packages

Usage:
    python export_snowflake_ddl.py

Connection details are read from environment variables (see CONFIG below),
or you can hardcode them in the CONFIG dict.

Authentication - choose ONE:
    Password:  set SNOWFLAKE_PASSWORD
    Key-pair:  set SNOWFLAKE_PRIVATE_KEY_PATH (path to your PEM private key file)
               and, if the key is encrypted, SNOWFLAKE_PRIVATE_KEY_PASSPHRASE
"""

import os
import sys
import re
import traceback
from pathlib import Path

import snowflake.connector
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization

# --------------------------------------------------------------------------
# CONFIG - fill these in, or set as environment variables before running
# --------------------------------------------------------------------------
CONFIG = {
    "account": os.environ.get("SNOWFLAKE_ACCOUNT", "EGTCZUV-CS"),
    "user": os.environ.get("SNOWFLAKE_USER", "ASMITH"),
    "database": os.environ.get("SNOWFLAKE_DATABASE", "ASDB"),    # required - db to export
    "role": os.environ.get("SNOWFLAKE_ROLE", "DEVELOPER"),            # optional
    "warehouse": os.environ.get("SNOWFLAKE_WAREHOUSE", "SANDBOX_WH"),  # optional

    # --- Authentication: choose ONE of the two methods below ---

    # Method 1: password auth
    "password": os.environ.get("SNOWFLAKE_PASSWORD", ""),

    # Method 2: key-pair auth (used if private_key_path is set)
    "private_key_path": os.environ.get("SNOWFLAKE_PRIVATE_KEY_PATH", "C:/Users/AmySmith/.ssh/snowflake_rsa_key.pem"),
    # Only needed if the private key file is encrypted with a passphrase.
    # Leave blank / unset if the key is unencrypted.
    "private_key_passphrase": os.environ.get("SNOWFLAKE_PRIVATE_KEY_PASSPHRASE", ""),
}

OUTPUT_ROOT = Path("db")

# Object types exportable via GET_DDL: (SHOW command, GET_DDL type keyword, output subfolder)
# NOTE: use "USER PROCEDURES" / "USER FUNCTIONS" (not the plain versions) so that
# Snowflake's built-in system procedures/functions (SYSTEM$..., Cortex builtins, etc.)
# are excluded - GET_DDL cannot be called on those anyway.
OBJECT_TYPES = [
    ("TABLES", "TABLE", "tables"),
    ("VIEWS", "VIEW", "views"),
#    ("MATERIALIZED VIEWS", "MATERIALIZED VIEW", "materialized_views"),
    ("USER PROCEDURES", "PROCEDURE", "procedures"),
    ("USER FUNCTIONS", "FUNCTION", "functions"),
    ("SEQUENCES", "SEQUENCE", "sequences"),
    ("FILE FORMATS", "FILE_FORMAT", "file_formats"),
    ("STREAMS", "STREAM", "streams"),
    ("TASKS", "TASK", "tasks"),
]
# Stages are handled separately (see export_stages) because GET_DDL does NOT
# support the STAGE object type - Snowflake has no direct way to retrieve
# stage DDL as text, so we reconstruct it from SHOW STAGES + DESCRIBE STAGE.


def sanitize_filename(name: str) -> str:
    """Make a safe filename from an object name (handles overloaded
    procedure/function signatures like FOO(NUMBER, VARCHAR))."""
    name = name.strip()
    name = re.sub(r'[\\/*?:"<>|]', "_", name)
    name = re.sub(r"\s+", "_", name)
    return name[:200]  # keep filenames reasonable


def load_private_key(key_path: str, passphrase: str):
    """Load a PEM private key file and return DER-encoded PKCS8 bytes,
    the format snowflake-connector-python expects for the private_key param."""
    with open(key_path, "rb") as f:
        key_data = f.read()

    pwd_bytes = passphrase.encode() if passphrase else None

    private_key = serialization.load_pem_private_key(
        key_data, password=pwd_bytes, backend=default_backend()
    )

    return private_key.private_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


def connect():
    required = ("account", "user", "database")
    missing = [k for k in required if not CONFIG[k]]
    if missing:
        sys.exit(
            f"Missing required config: {missing}. "
            f"Set them in CONFIG or as environment variables "
            f"(SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER, SNOWFLAKE_DATABASE, ...)."
        )

    if not CONFIG["password"] and not CONFIG["private_key_path"]:
        sys.exit(
            "No authentication method configured. Set either "
            "SNOWFLAKE_PASSWORD or SNOWFLAKE_PRIVATE_KEY_PATH."
        )

    conn_kwargs = {
        "account": CONFIG["account"],
        "user": CONFIG["user"],
        "database": CONFIG["database"],
    }
    if CONFIG["role"]:
        conn_kwargs["role"] = CONFIG["role"]
    if CONFIG["warehouse"]:
        conn_kwargs["warehouse"] = CONFIG["warehouse"]

    if CONFIG["private_key_path"]:
        print(f"Using key-pair auth with private key: {CONFIG['private_key_path']}")
        conn_kwargs["private_key"] = load_private_key(
            CONFIG["private_key_path"], CONFIG["private_key_passphrase"]
        )
    else:
        conn_kwargs["password"] = CONFIG["password"]

    return snowflake.connector.connect(**conn_kwargs)


def get_schemas(cur, database):
    cur.execute(f"SHOW SCHEMAS IN DATABASE {database}")
    rows = cur.fetchall()
    cols = [c[0] for c in cur.description]
    name_idx = cols.index("name")
    # skip Snowflake's internal INFORMATION_SCHEMA
    return [r[name_idx] for r in rows if r[name_idx].upper() != "INFORMATION_SCHEMA"]


def get_objects(cur, show_type, database, schema):
    """Run SHOW <TYPE> IN SCHEMA and return list of fully-qualified names
    (handling function/procedure argument signatures)."""
    try:
        cur.execute(f'SHOW {show_type} IN SCHEMA "{database}"."{schema}"')
    except Exception as e:
        return [], str(e)

    rows = cur.fetchall()
    cols = [c[0] for c in cur.description]
    name_idx = cols.index("name")

    # Procedures/functions need their argument signature for GET_DDL to
    # resolve overloads correctly. The "arguments" column looks like
    # FOO(NUMBER, VARCHAR) RETURN NUMBER - we need the part before RETURN.
    args_idx = cols.index("arguments") if "arguments" in cols else None

    objects = []
    for r in rows:
        base_name = r[name_idx]
        if args_idx is not None and r[args_idx]:
            # e.g. "FOO(NUMBER, VARCHAR) RETURN NUMBER" -> "FOO(NUMBER, VARCHAR)"
            sig = r[args_idx].split(" RETURN ")[0]
            objects.append((base_name, sig))
        else:
            objects.append((base_name, base_name))
    return objects, None

def enrich_dynamic_table_info(cur, database, schema, name, ddl):
    """GET_DDL reproduces the ORIGINAL declared CREATE DYNAMIC TABLE statement,
    not the live resolved state. This means it can under-report three things:
      - column types (if the original CREATE let Snowflake infer them from
        the query, rather than declaring them explicitly)
      - REFRESH_MODE (Snowflake's own docs: "The CREATE statement does not
        report the resolved refresh mode. Run SHOW DYNAMIC TABLES to confirm
        the mode.")
      - DATA_RETENTION_TIME_IN_DAYS / MAX_DATA_EXTENSION_TIME_IN_DAYS (only
        shown if explicitly set at creation time, same as file format
        properties elsewhere in this script)

    Rather than rewriting the CREATE statement text (risky - a parsing
    mistake could produce a file that fails or silently recreates the wrong
    thing), this prepends an informational comment block with the actual
    current values pulled from SHOW DYNAMIC TABLES / DESCRIBE TABLE /
    SHOW PARAMETERS. The executable CREATE statement below is untouched.
    """
    if "dynamic table" not in ddl.lower():
        return ddl  # not a dynamic table - nothing to enrich

    notes = ["-- --- Enrichment: actual resolved values (GET_DDL shows only the declared CREATE statement) ---"]

    try:
        cur.execute(f"SHOW DYNAMIC TABLES LIKE '{name}' IN SCHEMA \"{database}\".\"{schema}\"")
        rows = cur.fetchall()
        cols = [c[0] for c in cur.description]
        if rows:
            d = dict(zip(cols, rows[0]))
            if "refresh_mode" in d:
                notes.append(f"-- Actual REFRESH_MODE (SHOW DYNAMIC TABLES): {d['refresh_mode']}")
            if d.get("refresh_mode_reason"):
                notes.append(f"-- refresh_mode_reason: {d['refresh_mode_reason']}")
    except Exception:
        pass  # enrichment is best-effort; don't fail the whole export over it

    try:
        cur.execute(f'DESCRIBE TABLE "{database}"."{schema}"."{name}"')
        rows = cur.fetchall()
        cols = [c[0] for c in cur.description]
        name_idx = cols.index("name")
        type_idx = cols.index("type")
        notes.append("-- Actual column types (DESCRIBE TABLE):")
        for r in rows:
            notes.append(f"--   {r[name_idx]} {r[type_idx]}")
    except Exception:
        pass

    try:
        cur.execute(
            f'SHOW PARAMETERS LIKE \'%DATA_RETENTION%\' IN TABLE "{database}"."{schema}"."{name}"'
        )
        rows = cur.fetchall()
        cols = [c[0] for c in cur.description]
        key_idx = cols.index("key")
        val_idx = cols.index("value")
        for r in rows:
            notes.append(f"-- {r[key_idx]} (current value) = {r[val_idx]}")
    except Exception:
        pass

    if len(notes) == 1:
        return ddl  # nothing useful retrieved
    return "\n".join(notes) + "\n\n" + ddl

def export_object(cur, ddl_type, database, schema, base_name, qualified_name, out_dir, errors):
    fq = f'"{database}"."{schema}".{qualified_name}' if "(" in qualified_name else \
         f'"{database}"."{schema}"."{qualified_name}"'
    try:
        cur.execute(f"SELECT GET_DDL('{ddl_type}', '{fq}')")
        ddl = cur.fetchone()[0]
        if ddl_type == "TABLE":
            ddl = enrich_dynamic_table_info(cur, database, schema, base_name, ddl)
        out_path = out_dir / f"{sanitize_filename(base_name)}.sql"
        out_path.write_text(ddl + "\n", encoding="utf-8")
        return True
    except Exception as e:
        errors.append(f"{ddl_type} {fq}: {e}")
        return False


def export_stages(cur, database, schema, out_dir, errors):
    """GET_DDL does not support the STAGE object type, so stage DDL is
    reconstructed from SHOW STAGES + DESCRIBE STAGE output instead.

    This is best-effort: it captures URL, stage type, storage integration,
    comment, and file-format/copy-option settings that differ from Snowflake's
    defaults. It will NOT recover storage credentials (AWS keys, SAS tokens,
    etc.) - Snowflake never exposes those back out, by design, through any
    interface. If your stage uses inline CREDENTIALS, you'll need to
    re-supply them manually when recreating it.
    """
    try:
        cur.execute(f'SHOW STAGES IN SCHEMA "{database}"."{schema}"')
    except Exception as e:
        errors.append(f"SHOW STAGES IN SCHEMA {database}.{schema}: {e}")
        return 0

    show_rows = cur.fetchall()
    show_cols = [c[0] for c in cur.description]
    if not show_rows:
        return 0

    out_dir.mkdir(parents=True, exist_ok=True)
    count = 0

    for row in show_rows:
        show = dict(zip(show_cols, row))
        name = show.get("name")
        fq = f'"{database}"."{schema}"."{name}"'

        try:
            cur.execute(f"DESCRIBE STAGE {fq}")
            desc_rows = cur.fetchall()
            desc_cols = [c[0] for c in cur.description]
        except Exception as e:
            errors.append(f"DESCRIBE STAGE {fq}: {e}")
            continue

        lines = [
            f"-- Reconstructed from SHOW STAGES + DESCRIBE STAGE (GET_DDL does not support STAGE objects).",
            f"-- Review before use: storage credentials are never exposed by Snowflake and are omitted below.",
            f'CREATE OR REPLACE STAGE "{database}"."{schema}"."{name}"',
        ]

        url = show.get("url")
        if url:
            lines.append(f"  URL = '{url}'")

        storage_integration = show.get("storage_integration")
        if storage_integration:
            lines.append(f"  STORAGE_INTEGRATION = {storage_integration}")

        if show.get("has_credentials") == "Y":
            lines.append("  -- CREDENTIALS = (...)  <- not recoverable; re-supply manually")

        if show.get("has_encryption_key") == "Y":
            lines.append("  -- ENCRYPTION = (...)   <- not recoverable in full; re-supply manually")

        # Pull non-default STAGE_FILE_FORMAT / STAGE_COPY_OPTIONS properties
        file_format_props = []
        copy_option_props = []
        for d in desc_rows:
            drow = dict(zip(desc_cols, d))
            parent = drow.get("parent_property")
            prop = drow.get("property")
            val = drow.get("property_value")
            default = drow.get("property_default")
            if val is None:
                continue
            if parent == "STAGE_FILE_FORMAT":
                # Always keep TYPE even if it matches Snowflake's default -
                # omitting it changes meaning (implicit default vs. explicit
                # declaration), and CSV happens to BE the default TYPE, which
                # was previously causing FILE_FORMAT to be dropped entirely.
                if prop == "TYPE" or val != default:
                    file_format_props.append((prop, val))
            elif parent == "STAGE_COPY_OPTIONS":
                if val != default:
                    copy_option_props.append((prop, val))

        if file_format_props:
            inner = ", ".join(f"{p} = {v}" for p, v in file_format_props)
            lines.append(f"  FILE_FORMAT = ({inner})")

        if copy_option_props:
            inner = " ".join(f"{p} = {v}" for p, v in copy_option_props)
            lines.append(f"  COPY_OPTIONS = ({inner})")

        comment = show.get("comment")
        if comment:
            escaped = comment.replace("'", "''")
            lines.append(f"  COMMENT = '{escaped}'")

        ddl = "\n".join(lines) + ";\n"
        out_path = out_dir / f"{sanitize_filename(name)}.sql"
        out_path.write_text(ddl, encoding="utf-8")
        count += 1

    return count


def main():
    conn = connect()
    cur = conn.cursor()
    database = CONFIG["database"]

    OUTPUT_ROOT.mkdir(exist_ok=True)
    errors = []
    summary = {}

    print(f"Connecting to Snowflake and exporting DDL for database: {database}")

    try:
        schemas = get_schemas(cur, database)
    except Exception as e:
        sys.exit(f"Failed to list schemas: {e}")

    print(f"Found {len(schemas)} schema(s): {', '.join(schemas)}")

    for schema in schemas:
        print(f"\nSchema: {schema}")
        schema_dir = OUTPUT_ROOT / database / schema

        for show_type, ddl_type, subfolder in OBJECT_TYPES:
            objects, err = get_objects(cur, show_type, database, schema)
            if err:
                errors.append(f"SHOW {show_type} IN SCHEMA {database}.{schema}: {err}")
                continue
            if not objects:
                continue

            out_dir = schema_dir / subfolder
            out_dir.mkdir(parents=True, exist_ok=True)

            count = 0
            for base_name, qualified_name in objects:
                ok = export_object(
                    cur, ddl_type, database, schema, base_name, qualified_name,
                    out_dir, errors
                )
                if ok:
                    count += 1

            if count:
                print(f"  {subfolder}: exported {count}/{len(objects)}")
            summary[subfolder] = summary.get(subfolder, 0) + count

        # Stages handled separately - GET_DDL doesn't support them
        stage_count = export_stages(cur, database, schema, schema_dir / "stages", errors)
        if stage_count:
            print(f"  stages: exported {stage_count} (reconstructed, review before reuse)")
        summary["stages"] = summary.get("stages", 0) + stage_count

    # Write summary + error log
    summary_path = OUTPUT_ROOT / "_summary.txt"
    with summary_path.open("w", encoding="utf-8") as f:
        f.write(f"DDL export summary for database: {database}\n\n")
        for k, v in summary.items():
            f.write(f"{k}: {v}\n")
        f.write(f"\nErrors: {len(errors)}\n")

    if errors:
        errors_path = OUTPUT_ROOT / "_errors.log"
        with errors_path.open("w", encoding="utf-8") as f:
            f.write("\n".join(errors))
        print(f"\nCompleted with {len(errors)} error(s). See {errors_path}")
    else:
        print("\nCompleted with no errors.")

    print(f"Output written to: {OUTPUT_ROOT.resolve()}")

    cur.close()
    conn.close()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)