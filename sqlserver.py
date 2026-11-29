"""Conexiones ODBC a SQL Server y transacciones compartidas por ambas interfaces."""
from pathlib import Path
import json
import os
import re
import pyodbc


ROOT = Path(__file__).resolve().parent
SETTINGS = json.loads((ROOT / "sqlserver.json").read_text(encoding="utf-8-sig"))


def database():
    return os.environ.get("JUNIORS_SQL_DATABASE") or SETTINGS["database"]

def instance():
    return os.environ.get("JUNIORS_SQL_SERVER") or SETTINGS["server"]


def raw(autocommit=False, catalog=None):
    server = instance()
    name = catalog or database()
    def quote(value):
        return "{" + value.replace("}", "}}") + "}"
    local = server.lower().split("\\")[0] in {".","localhost","127.0.0.1","(localdb)","(local)"}
    connection = pyodbc.connect(
        "DRIVER={ODBC Driver 18 for SQL Server};SERVER="+quote(server)+";DATABASE="+quote(name)
        +";Trusted_Connection=yes;Encrypt=yes;TrustServerCertificate="+("yes" if local else "no")+";",
        timeout=8, autocommit=autocommit)
    connection.execute("SET ANSI_NULLS ON; SET ANSI_PADDING ON; SET ANSI_WARNINGS ON; SET ARITHABORT ON; "
                       "SET CONCAT_NULL_YIELDS_NULL ON; SET QUOTED_IDENTIFIER ON; SET NUMERIC_ROUNDABORT OFF; SET XACT_ABORT ON;")
    return connection


class Row:
    def __init__(self, columns, values):
        self.columns = columns
        self.values = values

    def keys(self):
        return self.columns.keys()

    def __getitem__(self, key):
        return self.values[self.columns[key] if isinstance(key,str) else key]

    def __iter__(self):
        return iter(self.values)


class Result:
    def __init__(self, cursor):
        self.rowcount = cursor.rowcount
        self.rows = []
        if cursor.description:
            columns = {column[0]:i for i,column in enumerate(cursor.description)}
            self.rows = [Row(columns,r) for r in cursor.fetchall()]
        self.remaining = iter(self.rows)

    def fetchone(self):
        return next(self.remaining, None)

    def fetchall(self):
        return list(self.remaining)

    def __iter__(self):
        return self.remaining

    @property
    def lastrowid(self):
        return self.rows[0][0]


class Connection:
    def __init__(self):
        self.connection = raw()

    def execute(self, sql, parameters=()):
        cursor = self.connection.cursor()
        try:
            cursor.execute(sql, tuple(parameters))
            result = Result(cursor)
            while cursor.nextset():
                pass
            return result
        finally:
            cursor.close()

    def executemany(self, sql, rows):
        rows = list(rows)
        if rows:
            cursor = self.connection.cursor()
            try:
                cursor.executemany(sql,rows)
            finally:
                cursor.close()

    def lock(self, write):
        mode = "Exclusive" if write else "Shared"
        self.execute("""IF @@TRANCOUNT=0 BEGIN TRANSACTION; DECLARE @r int;
            EXEC @r=sys.sp_getapplock @Resource=N'JuniorsControl.operaciones', @LockMode=?,
            @LockOwner='Transaction', @LockTimeout=12000;
            IF @r<0 THROW 51000, N'No se pudo reservar la transacción. Reintenta.', 1;""",(mode,))

    def close(self):
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, kind, value, trace):
        if kind is None:
            self.connection.commit()
        else:
            self.connection.rollback()


def connect():
    return Connection()


def _aplicar_v4(db):
    for batch in re.split(r"(?im)^GO\s*$", (ROOT/"sql/atencion_v4.sql").read_text(encoding="utf8")):
        if batch.strip():
            db.execute(batch)


def _aplicar_v14(db):
    from gestion import reserve_pending_wastes

    db.execute((ROOT/"sql/reservas_mermas_v14.sql").read_text(encoding="utf8"))
    reserve_pending_wastes(db)


def _aplicar_v17(db):
    for batch in (ROOT/"sql/unidades_insumos_v17.sql").read_text(encoding="utf8").split("\nGO\n"):
        db.execute(batch)

def _aplicar_v21(db):
    for batch in (ROOT/"sql/boletas_gastos_v21.sql").read_text(encoding="utf8").split("\nGO\n"):
        db.execute(batch)


def _aplicar_v22(db):
    from gestion import register_existing_purchase_expenses

    for batch in (ROOT/"sql/gastos_compras_v22.sql").read_text(encoding="utf8").split("\nGO\n"):
        db.execute(batch)
    register_existing_purchase_expenses(db)


def aplicar_areas_operativas(db):
    db.execute((ROOT/"sql/responsables_area_v24.sql").read_text(encoding="utf8"))


def _aplicar_v25(db):
    from gestion import register_existing_waste_costs

    db.execute((ROOT/"sql/gastos_mermas_whatsapp_v25.sql").read_text(encoding="utf8"))
    register_existing_waste_costs(db)


def preparar(db):
    if db.execute("SELECT DB_ID()").fetchone()[0] <= 4:
        raise ValueError("Elige una base exclusiva de JuniorsControl.")
    db.lock(write=True)
    if db.execute("SELECT OBJECT_ID('dbo.juniors_version','U')").fetchone()[0]:
        version = db.execute("SELECT version FROM dbo.juniors_version").fetchone()[0]
        if version == 1:
            db.execute("ALTER TABLE dbo.users ADD username nvarchar(40) NULL, deleted bit NOT NULL DEFAULT 0")
            db.execute("CREATE UNIQUE INDEX ux_users_username ON dbo.users(username) WHERE username IS NOT NULL")
            db.execute("UPDATE dbo.juniors_version SET version=2 WHERE version=1")
            version = 2
        if version == 3:
            db.execute((ROOT/"sql/compatibilidad_codigos_v3.sql").read_text(encoding="utf8"))
            _aplicar_v4(db)
            version = 4
        if version == 4:
            db.execute((ROOT/"sql/detalles_v5.sql").read_text(encoding="utf8"))
            version = 5
        if version == 5:
            db.execute((ROOT/"sql/solicitudes_v6.sql").read_text(encoding="utf8"))
            version = 6
        if version == 6:
            db.execute((ROOT/"sql/jornadas_v7.sql").read_text(encoding="utf8"))
            version = 7
        if version == 7:
            db.execute((ROOT/"sql/deshacer_v8.sql").read_text(encoding="utf8"))
            version = 8
        if version == 8:
            db.execute((ROOT/"sql/anular_venta_v9.sql").read_text(encoding="utf8"))
            version = 9
        if version == 9:
            db.execute((ROOT/"sql/para_llevar_v10.sql").read_text(encoding="utf8"))
            version = 10
        if version == 10:
            db.execute((ROOT/"sql/porciones_v11.sql").read_text(encoding="utf8"))
            version = 11
        if version == 11:
            db.execute((ROOT/"sql/categorias_atencion_v12.sql").read_text(encoding="utf8"))
            version = 12
        if version == 12:
            db.execute((ROOT/"sql/areas_insumos_v13.sql").read_text(encoding="utf8"))
            version = 13
        if version == 13:
            _aplicar_v14(db)
            version = 14
        if version == 14:
            db.execute((ROOT/"sql/pagos_mixtos_v15.sql").read_text(encoding="utf8"))
            version = 15
        if version == 15:
            db.execute((ROOT/"sql/lotes_compras_v16.sql").read_text(encoding="utf8"))
            version = 16
        if version == 16:
            _aplicar_v17(db)
            version = 17
        if version == 17:
            db.execute((ROOT/"sql/retirar_detalles_v18.sql").read_text(encoding="utf8"))
            version = 18
        if version == 18:
            db.execute((ROOT/"sql/anular_cobradas_v19.sql").read_text(encoding="utf8"))
            version = 19
        if version == 19:
            db.execute((ROOT/"sql/envio_lotes_v20.sql").read_text(encoding="utf8"))
            version = 20
        if version == 20:
            _aplicar_v21(db)
            version = 21
        if version == 21:
            _aplicar_v22(db)
            version = 22
        if version == 22:
            db.execute((ROOT/"sql/pechuga_filetes_v23.sql").read_text(encoding="utf8"))
            version = 23
        if version == 23:
            aplicar_areas_operativas(db)
            version = 24
        if version == 24:
            _aplicar_v25(db)
            version = 25
        if version == 25:
            db.execute((ROOT/"sql/perdidas_recepcion_v26.sql").read_text(encoding="utf8"))
            version = 26
        if version == 26:
            return
        if version != 2:
            raise ValueError("Versión de esquema incompatible.")
    else:
        if db.execute("SELECT TOP(1) name FROM sys.tables WHERE is_ms_shipped=0").fetchone():
            raise ValueError("La instalación inicial requiere una base vacía dedicada a JuniorsControl.")
        for batch in re.split(r"(?im)^GO\s*$", (ROOT/"esquema.sql").read_text(encoding="utf8")):
            if batch.strip():
                db.execute(batch)
    db.execute((ROOT/"sql/acceso_v3.sql").read_text(encoding="utf8"))
    db.execute((ROOT/"sql/compatibilidad_codigos_v3.sql").read_text(encoding="utf8"))
    _aplicar_v4(db)
    db.execute((ROOT/"sql/detalles_v5.sql").read_text(encoding="utf8"))
    db.execute((ROOT/"sql/solicitudes_v6.sql").read_text(encoding="utf8"))
    db.execute((ROOT/"sql/jornadas_v7.sql").read_text(encoding="utf8"))
    db.execute((ROOT/"sql/deshacer_v8.sql").read_text(encoding="utf8"))
    db.execute((ROOT/"sql/anular_venta_v9.sql").read_text(encoding="utf8"))
    db.execute((ROOT/"sql/para_llevar_v10.sql").read_text(encoding="utf8"))
    db.execute((ROOT/"sql/porciones_v11.sql").read_text(encoding="utf8"))
    db.execute((ROOT/"sql/categorias_atencion_v12.sql").read_text(encoding="utf8"))
    db.execute((ROOT/"sql/areas_insumos_v13.sql").read_text(encoding="utf8"))
    _aplicar_v14(db)
    db.execute((ROOT/"sql/pagos_mixtos_v15.sql").read_text(encoding="utf8"))
    db.execute((ROOT/"sql/lotes_compras_v16.sql").read_text(encoding="utf8"))
    _aplicar_v17(db)
    db.execute((ROOT/"sql/retirar_detalles_v18.sql").read_text(encoding="utf8"))
    db.execute((ROOT/"sql/anular_cobradas_v19.sql").read_text(encoding="utf8"))
    db.execute((ROOT/"sql/envio_lotes_v20.sql").read_text(encoding="utf8"))
    _aplicar_v21(db)
    _aplicar_v22(db)
    db.execute((ROOT/"sql/pechuga_filetes_v23.sql").read_text(encoding="utf8"))
    aplicar_areas_operativas(db)
    _aplicar_v25(db)
    db.execute((ROOT/"sql/perdidas_recepcion_v26.sql").read_text(encoding="utf8"))
