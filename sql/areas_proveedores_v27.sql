ALTER TABLE dbo.g_supplier_contacts ADD areas nvarchar(160) NOT NULL
    CONSTRAINT DF_g_supplier_contacts_areas DEFAULT N'[]' CHECK (ISJSON(areas)=1);

UPDATE dbo.juniors_version SET version=27 WHERE version=26;
