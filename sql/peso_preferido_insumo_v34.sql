ALTER TABLE dbo.inv_items ADD default_piece_grams bigint NULL
    CONSTRAINT ck_inv_items_default_piece_grams CHECK (default_piece_grams BETWEEN 1 AND 1000000);
GO
UPDATE dbo.inv_items SET default_piece_grams=display_unit_milli
WHERE LOWER(LTRIM(RTRIM(unit))) IN (N'kg',N'kgs',N'kilo',N'kilos',N'kilogramo',N'kilogramos')
  AND display_unit_milli BETWEEN 1 AND 1000000;

UPDATE dbo.inv_items SET default_piece_grams=display_unit_milli/1000
WHERE LOWER(LTRIM(RTRIM(unit))) IN (N'g',N'gramo',N'gramos')
  AND display_unit_milli BETWEEN 1000 AND 1000000000 AND display_unit_milli%1000=0;

UPDATE dbo.juniors_version SET version=34 WHERE version=33;
