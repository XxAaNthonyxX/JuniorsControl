CREATE TABLE dbo.inv_custom_areas (
    name nvarchar(40) NOT NULL PRIMARY KEY
);

CREATE TABLE dbo.inv_item_categories (
    name nvarchar(120) NOT NULL PRIMARY KEY
);

INSERT INTO dbo.inv_item_categories(name)
SELECT name FROM (VALUES (N'Carnes'),(N'Verduras'),(N'Bebidas'),(N'Tragos')) AS defaults(name);

INSERT INTO dbo.inv_item_categories(name)
SELECT DISTINCT LTRIM(RTRIM(i.category)) FROM dbo.inv_items AS i
WHERE LTRIM(RTRIM(i.category))<>N'' AND LEN(LTRIM(RTRIM(i.category)))<=120
  AND NOT EXISTS (SELECT 1 FROM dbo.inv_item_categories AS c WHERE LOWER(c.name)=LOWER(LTRIM(RTRIM(i.category))));

DECLARE @areas_check sysname;
SELECT @areas_check=name FROM sys.check_constraints
WHERE parent_object_id=OBJECT_ID(N'dbo.g_supplier_contacts')
  AND parent_column_id=COLUMNPROPERTY(parent_object_id,N'areas','ColumnId');
IF @areas_check IS NOT NULL
BEGIN
    DECLARE @drop_areas_check nvarchar(300)=N'ALTER TABLE dbo.g_supplier_contacts DROP CONSTRAINT '+QUOTENAME(@areas_check);
    EXEC sys.sp_executesql @drop_areas_check;
END;
ALTER TABLE dbo.g_supplier_contacts DROP CONSTRAINT DF_g_supplier_contacts_areas;
ALTER TABLE dbo.g_supplier_contacts ALTER COLUMN areas nvarchar(max) NOT NULL;
ALTER TABLE dbo.g_supplier_contacts ADD CONSTRAINT DF_g_supplier_contacts_areas DEFAULT N'[]' FOR areas,
    CONSTRAINT CK_g_supplier_contacts_areas_json CHECK(ISJSON(areas)=1);

UPDATE dbo.juniors_version SET version=39 WHERE version=38;
