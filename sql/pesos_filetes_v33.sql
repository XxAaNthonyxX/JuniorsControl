ALTER TABLE dbo.inv_lots ADD piece_milli bigint NULL CHECK (piece_milli>0);
ALTER TABLE dbo.inv_recipes ADD piece_milli bigint NULL CHECK (piece_milli>0);
ALTER TABLE dbo.inv_line_recipes ADD piece_milli bigint NULL CHECK (piece_milli>0);
ALTER TABLE dbo.g_lines ADD piece_milli bigint NULL CHECK (piece_milli>0);
ALTER TABLE dbo.g_receipts ADD piece_milli bigint NULL CHECK (piece_milli>0);
UPDATE dbo.juniors_version SET version=33 WHERE version=32;
