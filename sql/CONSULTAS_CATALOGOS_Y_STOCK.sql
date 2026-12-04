-- JuniorsControl | Ejecuta este archivo en la base que usa la aplicación.
-- NULL muestra todos los registros. Cambia los filtros para acotar las consultas.
DECLARE @Area nvarchar(40) = NULL;         -- Ejemplo: N'Barra'
DECLARE @Categoria nvarchar(120) = NULL;   -- Ejemplo: N'Tragos'
DECLARE @CodigoInsumo nvarchar(32) = NULL; -- Ejemplo: N'INS0017'
DECLARE @HoyLima nvarchar(10) = CONVERT(nvarchar(10), DATEADD(hour, -5, SYSUTCDATETIME()), 23);
DECLARE @Jornada nvarchar(10) = COALESCE((SELECT work_day FROM dbo.g_settings WHERE id=1), @HoyLima);
-- Puedes reemplazar la jornada activa por una fecha, por ejemplo: SET @Jornada = N'2026-11-30';

-- 1. Áreas. Muestra qué áreas existen y cuáles pueden recibir pedidos para preparar.
SELECT a.area AS [Área], a.preparacion AS [Recibe preparación], a.origen AS [Origen]
FROM (
    SELECT area, preparacion, N'Incluida' AS origen
    FROM (VALUES (N'Brasas',N'Sí'),(N'Parrillas',N'Sí'),(N'Barra',N'Sí'),
                 (N'Orientales',N'Sí'),(N'Limpieza y Atención',N'No')) AS base(area,preparacion)
    UNION ALL
    SELECT name,N'Sí',N'Personalizada' FROM dbo.inv_custom_areas
) AS a
WHERE @Area IS NULL OR a.area=@Area
ORDER BY a.area;

-- 2. Categorías. Muestra las categorías de Insumos y de Carta, incluso si están vacías.
SELECT c.catalogo AS [Catálogo], c.categoria AS [Categoría], c.asignados AS [Asignados]
FROM (
    SELECT N'Insumos' AS catalogo, cat.name AS categoria,
           (SELECT COUNT(*) FROM dbo.inv_items i WHERE i.category=cat.name) AS asignados
    FROM (SELECT name FROM dbo.inv_item_categories UNION SELECT category FROM dbo.inv_items WHERE category<>N'') AS cat
    UNION ALL
    SELECT N'Carta', cat.name,
           (SELECT COUNT(*) FROM dbo.inv_products p
            WHERE p.category=cat.name AND p.archived=0 AND p.parent_product_id IS NULL)
    FROM (SELECT name FROM dbo.menu_categories UNION SELECT category FROM dbo.inv_products) AS cat
) AS c
WHERE @Categoria IS NULL OR c.categoria=@Categoria
ORDER BY c.catalogo,c.categoria;

-- 3. Existencias físicas. Separa el stock total, el reservado y el disponible en lotes vigentes.
-- El pollo compartido se consulta en su insumo base, donde se guardan los lotes.
SELECT i.code AS [Código],i.name AS [Insumo],i.category AS [Categoría],i.area AS [Área],
       i.unit AS [Unidad de referencia],i.display_unit AS [Presentación],
       i.display_unit_milli/1000.0 AS [Equivalencia por presentación],
       COALESCE(SUM(l.physical),0)/1000.0 AS [Stock físico],
       COALESCE(SUM(l.reserved),0)/1000.0 AS [Reservado],
       COALESCE(SUM(CASE WHEN l.expiry IS NULL OR l.expiry>=@HoyLima
                         THEN l.physical-l.reserved ELSE 0 END),0)/1000.0 AS [Disponible],
       i.min_qty/1000.0 AS [Stock mínimo]
FROM dbo.inv_items i
LEFT JOIN dbo.inv_lots l ON l.item_id=i.id
WHERE (@Area IS NULL OR i.area=@Area)
  AND (@Categoria IS NULL OR i.category=@Categoria)
  AND (@CodigoInsumo IS NULL OR i.code=@CodigoInsumo)
  AND NOT EXISTS (SELECT 1 FROM dbo.inv_stock_equivalents e WHERE e.item_id=i.id)
GROUP BY i.id,i.code,i.name,i.category,i.area,i.unit,i.display_unit,i.display_unit_milli,i.min_qty
ORDER BY i.area,i.name;

-- 4. Movimientos. Permite rastrear entradas y salidas, su lote, motivo y responsable.
SELECT TOP (200) m.at AS [Fecha y hora],i.code AS [Código],i.name AS [Insumo],
       COALESCE(c.area,i.area) AS [Área del movimiento],l.id AS [Número de lote],
       l.chicken_cut AS [Corte],l.piece_milli/1000.0 AS [Equivalencia por pieza],
       m.delta/1000.0 AS [Movimiento],i.unit AS [Unidad de referencia],
       m.reason AS [Motivo],m.ref AS [Referencia],m.operator AS [Responsable]
FROM dbo.inv_moves m
JOIN dbo.inv_lots l ON l.id=m.lot_id
JOIN dbo.inv_items i ON i.id=l.item_id
LEFT JOIN dbo.inv_move_context c ON c.move_id=m.id
WHERE (@Area IS NULL OR COALESCE(c.area,i.area)=@Area)
  AND (@Categoria IS NULL OR i.category=@Categoria)
  AND (@CodigoInsumo IS NULL OR i.code=@CodigoInsumo)
ORDER BY m.id DESC;

-- 5. Carta y recetas. Relaciona cada producto con sus insumos y muestra el stock manual de Tragos.
SELECT p.name AS [Producto],p.category AS [Categoría de Carta],p.prep_area AS [Área de preparación],
       p.price/100.0 AS [Precio en soles],COALESCE(i.name,manual.name) AS [Insumo],
       r.amount/1000.0 AS [Cantidad por venta],COALESCE(i.unit,manual.unit) AS [Unidad de referencia],
       r.piece_milli/1000.0 AS [Equivalencia por pieza],
       CASE WHEN p.manual_stock_item_id IS NOT NULL THEN N'Manual' ELSE N'Por receta' END AS [Stock]
FROM dbo.inv_products p
LEFT JOIN dbo.inv_recipes r ON r.product_id=p.id
LEFT JOIN dbo.inv_items i ON i.id=r.item_id
LEFT JOIN dbo.inv_items manual ON manual.id=p.manual_stock_item_id
WHERE p.archived=0
  AND (@Area IS NULL OR p.prep_area=@Area)
  AND (@Categoria IS NULL OR p.category=@Categoria)
  AND (@CodigoInsumo IS NULL OR COALESCE(i.code,manual.code)=@CodigoInsumo)
ORDER BY p.prep_area,p.name,i.name;

-- 6. Comandas. Lista los detalles de la jornada con su área, estado y horario de envío o entrega.
SELECT o.day AS [Jornada],o.number AS [Número de comanda],o.table_name AS [Referencia],
       o.delivery_driver AS [Motorizado],d.detail_no AS [Detalle],
       COALESCE(d.closed_name,l.name,p.name) AS [Producto],d.qty AS [Cantidad],
       COALESCE(d.area,p.prep_area) AS [Área],COALESCE(d.status,N'Pendiente de envío') AS [Estado del detalle],
       o.status AS [Estado de la comanda],d.sent_at AS [Enviado],d.delivered_at AS [Entregado]
FROM dbo.inv_orders o
JOIN dbo.inv_details d ON d.order_id=o.id
JOIN dbo.inv_products p ON p.id=d.product_id
LEFT JOIN dbo.inv_lines l ON l.order_id=o.id AND l.product_id=d.product_id
WHERE o.day=@Jornada
  AND (@Area IS NULL OR COALESCE(d.area,p.prep_area)=@Area)
  AND (@Categoria IS NULL OR p.category=@Categoria)
ORDER BY o.number DESC,d.detail_no;
