from unittest import TestCase
from unittest.mock import Mock, patch

from test_atencion_v4 import ADMIN
import gestion
import inventario as inv


class TestUnidadesDeInsumo(TestCase):
    def test_registrar_sin_categoria_y_conservar_categoria_al_editar(self):
        values={"name":"Inca cola (600ml)","area":"barra","unit":"unidad","min_qty":15,"warn_days":10,
                "perishable":True,"transformable":False}
        db=Mock()
        db.execute.return_value.fetchone.return_value=(14,)
        with patch.object(inv,"_next_item_code",return_value="INS0014"):
            self.assertEqual(inv.act(db,ADMIN,"inv.item",values),{"id":14,"code":"INS0014"})
        query,args=db.execute.call_args.args
        self.assertEqual(query.count("?"),len(args))
        self.assertEqual(args,(14,"INS0014","Inca cola (600ml)","","Barra","unidad",15000,10,True,False))

        db=Mock()
        db.execute.return_value.fetchone.return_value=None
        legacy={"id":14,"code":"INS0014","category":"Bebidas","area":"Barra","unit":"unidad",
                "min_qty":15000,"perishable":True}
        with patch.object(inv,"_item",return_value=legacy):
            inv.act(db,ADMIN,"inv.item",dict(values,id=14,name="Inca cola personal"))
        query,args=db.execute.call_args.args
        self.assertIn("category=?",query)
        self.assertEqual(args[:4],("INS0014","Inca cola personal","unidad","Bebidas"))

    def test_cambiar_area_reasigna_las_presentaciones_con_stock_compartido(self):
        db=Mock()
        db.execute.return_value.fetchone.return_value=None
        item={"id":14,"area":"Brasas"}
        with patch.object(inv,"_item",return_value=item),patch.object(inv.porciones,"resolve",return_value=(2,0)):
            result=inv.act(db,ADMIN,"inv.item_area",{"id":14,"area":"Parrillas"})
            self.assertEqual(result,{"id":14,"area":"Parrillas"})
            self.assertEqual(db.execute.call_args.args[1],("Parrillas",2,2))
            with self.assertRaisesRegex(ValueError,"área de insumos del catálogo"):
                inv.act(db,ADMIN,"inv.item_area",{"id":14,"area":"Bebidas"})

    def test_peso_opcional_se_guarda_y_se_puede_quitar_en_un_insumo_por_unidad(self):
        item={"id":14,"code":"INS0014","name":"Botella","area":"Barra","unit":"unidad","min_qty":1000,"perishable":False}
        payload={"id":14,"name":"Botella","area":"Barra","unit":"unidad","min_qty":1,"default_piece_grams":"250"}
        db=Mock()
        with patch.object(inv,"_item",return_value=item):
            for mode,grams in (("weighed",250),("unweighed",None)):
                inv.act(db,ADMIN,"inv.item",dict(payload,weighing=mode))
                db.execute.assert_called_with("UPDATE inv_items SET default_piece_grams=? WHERE id=?",(grams,14))
            with self.assertRaisesRegex(ValueError,"Peso por unidad"):
                inv.act(db,ADMIN,"inv.item",dict(payload,weighing="weighed",default_piece_grams="0"))

    def test_bistec_y_arroz_por_unidades_enteras(self):
        for name, label, size in (("Bistec de res","filetes",280), ("Arroz cocido","porciones",500)):
            item = {"display_unit":label, "display_unit_milli":size}
            with self.subTest(name=name):
                self.assertEqual(inv.item_quantity(name,{"unit":label,"value":3,"unit_milli":size},
                                                   unit="kg",item=item),3*size)
                for quantity in ({"unit":label,"value":1.5,"unit_milli":size},
                                 {"unit":label,"value":1,"unit_milli":size+1}, "0.125"):
                    with self.assertRaises(ValueError):
                        inv.item_quantity(name,quantity,unit="kg",item=item)

    def test_papa_acepta_solo_medios_kilos_y_respeta_el_historial(self):
        for value,expected in (("0.5",500),("1",1000),("1.5",1500)):
            self.assertEqual(inv.item_quantity("Papa para freír",value,unit="kg"),expected)
        with self.assertRaises(ValueError):
            inv.item_quantity("Papa para freír","1.25",unit="kg")
        self.assertEqual(inv.item_quantity("Papa para freír","1.25",unit="kg",previous=1250),1250)
        with self.assertRaises(ValueError):
            inv.item_quantity("Papa para freír","250",unit="g")

    def test_cambiar_unidad_solo_cambia_la_equivalencia(self):
        item = {"id":1,"name":"Arroz cocido","unit":"kg"}
        db = Mock()
        with patch.object(inv,"_item",return_value=item):
            inv.act(db,ADMIN,"inv.item_unit",{"id":1,"display_unit":"porciones","base_per_unit":"0.5"})
        db.execute.assert_called_once_with(
            "UPDATE inv_items SET display_unit=?,display_unit_milli=? WHERE id=?",("porciones",500,1))

    def test_bistec_y_chicha_usan_unidades_menores_enteras(self):
        self.assertEqual(inv.item_quantity("Bistec", {"unit": "g", "value": "280"}, unit="kg"), 280)
        self.assertEqual(inv.item_quantity("Chicha", {"unit": "mL", "value": "400"}, unit="L"), 400)
        for quantity in ({"unit": "g", "value": "280.5"}, {"unit": "mL", "value": "280"}, "0.28"):
            with self.subTest(quantity=quantity), self.assertRaises(ValueError):
                inv.item_quantity("Bistec", quantity, unit="kg")

    def test_papa_y_arroz_conservan_cantidades_decimales(self):
        for name in ("Papa para freír", "Arroz cocido"):
            with self.subTest(name=name):
                self.assertEqual(inv.item_quantity(name, "1.5", unit="kg"), 1500)

    def test_compra_en_gramos_con_cotizacion_por_kilo(self):
        item = {"id": 1, "name": "Bistec", "unit": "kg"}
        row = {"item_id": 1, "qty": {"unit": "g", "value": "1500"}, "unit_cents": 1200}
        with patch.object(gestion, "_item", return_value=item):
            self.assertEqual(gestion._lines(Mock(), [row]), [(1, 1500, 1200)])
        self.assertEqual(gestion._amount(1500, 1200), 1800)

    def test_carta_acepta_pesos_distintos_para_un_mismo_insumo(self):
        item={"name":"Bistec de res","unit":"kg","display_unit":"filetes","display_unit_milli":280}
        for grams in (250,350):
            self.assertEqual(inv.recipe_ingredient_quantity(item,{"grams":grams}),grams)
        self.assertEqual(inv.recipe_ingredient_quantity(dict(item,unit="g"),{"grams":250}),250000)
        with self.assertRaises(ValueError):
            inv.recipe_ingredient_quantity(dict(item,name="Papa para freír"),{"grams":250})

    def test_carta_usa_el_peso_de_inventario_y_la_cantidad_de_piezas(self):
        item={"id":5,"name":"Bistec","unit":"kg","default_piece_grams":250}
        db=Mock()
        self.assertEqual(inv._recipe_inventory_weight(db,item,{"inventory_piece":"250","count":"2"}),(500,250))
        db.execute.assert_not_called()
        db.execute.return_value.fetchone.return_value=None
        with self.assertRaisesRegex(ValueError,"registrado en Inventario"):
            inv._recipe_inventory_weight(db,item,{"inventory_piece":"350","count":"1"})

    def test_compra_de_dos_filetes_de_250_gramos_a_28_por_kilo(self):
        item={"id":1,"name":"Bistec de res","unit":"kg","display_unit":"filetes","display_unit_milli":280}
        weights={}
        with patch.object(gestion,"_item",return_value=item):
            self.assertEqual(gestion._lines(Mock(),[{"item_id":1,"qty":"2","piece_grams":"250","unit_cents":2800}],weights=weights),
                             [(1,500,2800)])
        self.assertEqual(weights,{1:250})
        self.assertEqual(gestion._amount(500,2800),1400)

    def test_recepcion_registra_solo_los_gramos_aprobados(self):
        receipt = {"id": 5, "item_id": 1, "approved_m": None, "qty_m": 1500, "line_id": None}
        item = {"id": 1, "name": "Bistec", "unit": "kg"}
        payload = {"id": 5, "approved": {"unit": "g", "value": "1250"},
                   "received": {"unit": "g", "value": "1500"}, "reason": "Parte rechazada"}
        with patch.object(gestion, "_one", return_value=receipt), \
             patch.object(gestion, "_item", return_value=item), \
             patch.object(inv, "business_day", return_value="2026-11-30"), \
             patch.object(inv, "receive", return_value=3) as receive:
            db = Mock()
            gestion._receive(db, ADMIN, payload)
            self.assertEqual(receive.call_args.args[3], 1250)
            self.assertIn("INSERT INTO g_incidents", db.execute.call_args.args[0])
