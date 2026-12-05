DECLARE @role_check sysname;
SELECT @role_check=name FROM sys.check_constraints
WHERE parent_object_id=OBJECT_ID(N'dbo.users') AND definition LIKE N'%recepcion%';
IF @role_check IS NOT NULL
BEGIN
    DECLARE @drop_check nvarchar(300)=N'ALTER TABLE dbo.users DROP CONSTRAINT '+QUOTENAME(@role_check);
    EXEC sys.sp_executesql @drop_check;
END;
ALTER TABLE dbo.users ADD CONSTRAINT ck_users_role CHECK(role IN ('admin','atencion','caja','area','recepcion','proveedor'));

ALTER TABLE dbo.g_supplier_contacts ADD catalog_id bigint IDENTITY(1,1) NOT NULL,
    account_email nvarchar(254) NULL;
GO
ALTER TABLE dbo.g_supplier_contacts ADD CONSTRAINT uq_supplier_catalog_id UNIQUE(catalog_id);
CREATE UNIQUE INDEX ux_supplier_account_email ON dbo.g_supplier_contacts(account_email) WHERE account_email IS NOT NULL;
CREATE TABLE dbo.g_supplier_prices (
    catalog_id bigint NOT NULL REFERENCES dbo.g_supplier_contacts(catalog_id),
    item_id bigint NOT NULL REFERENCES dbo.inv_items(id),
    unit_cents bigint NOT NULL CHECK(unit_cents>0),
    updated_at nvarchar(32) NOT NULL,
    PRIMARY KEY(catalog_id,item_id)
);
UPDATE dbo.juniors_version SET version=31 WHERE version=30;
