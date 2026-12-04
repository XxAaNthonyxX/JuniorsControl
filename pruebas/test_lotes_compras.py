from unittest import TestCase
from unittest.mock import Mock, patch

import gestion
from test_atencion_v4 import ADMIN, Cursor


DAY="2026-11-27"
CAJA={"id":9,"role":"caja","name":"Caja"}
PURCHASE={"id":2,"status":"Enviada","purchase_day":DAY,"version":2,"supplier":"Proveedor","assignee_id":None}


class TestLotesCompras(TestCase):
    def test_administracion_registra_catalogo_con_o_sin_precio_inicial(self):
        db=Mock()
        db.execute.return_value=Cursor()
        contact=dict(catalog_id=3,areas="[]")
        items=[dict(id=5,area="Parrillas"),dict(id=8,area="Barra")]
        request=dict(supplier="Proveedor",items=[dict(item_id=5,unit_cents=2800),dict(item_id=8)])
        with (patch.object(gestion,"_one",return_value=contact),patch.object(gestion,"_item",side_effect=items)):
            self.assertEqual(gestion._register_supplier_items(db,ADMIN,request),3)
        registered=list(db.executemany.call_args.args[1])
        self.assertEqual([row[:3] for row in registered],[(3,5,2800),(3,8,None)])
        self.assertEqual(db.execute.call_args.args[1],('["Parrillas", "Barra"]',3))

    def test_faltantes_reparten_la_misma_proporcion_y_no_compran_fracciones(self):
        lines=[dict(needed_m=10000,step_m=1000,unit_cents=100),dict(needed_m=20000,step_m=1000,unit_cents=100)]
        self.assertEqual(gestion._fair_shortage_quantities(lines,1500),[5000,10000])
        self.assertEqual(gestion._fair_shortage_quantities(lines,100),[0,1000])
        self.assertEqual(gestion._fair_shortage_quantities(lines,0),[0,0])
        lines=[dict(needed_m=1250,step_m=500,unit_cents=180),dict(needed_m=3000,step_m=1000,unit_cents=1200)]
        self.assertEqual(gestion._fair_shortage_quantities(lines,400),[1000,0])

    def test_confirmar_faltantes_envia_la_hoja_preparada_y_valida_la_previa(self):
        db=Mock()
        plan=dict(day=DAY,draft_id=2,signature="previa",total_cents=1400,lines=[
            dict(item_id=5,qty_m=500,unit_cents=2800,piece_milli=250,supplier="Proveedor"),
            dict(item_id=6,qty_m=0,unit_cents=0,piece_milli=None,supplier=""),
        ])
        purchase=dict(id=2,supplier="Proveedor")
        saved=[dict(id=7,item_id=5,qty_m=500,unit_cents=2800,piece_milli=250)]
        db.execute.side_effect=[Cursor(),Cursor(),Cursor(rows=saved),Cursor()]
        with (patch.object(gestion,"_shortage_plan",return_value=plan),patch.object(gestion,"_one",return_value=purchase),
              patch.object(gestion.inv,"today",return_value=DAY),
              patch.object(gestion,"_put_lines") as put,patch.object(gestion,"_dispatch_purchase") as send):
            with self.assertRaisesRegex(ValueError,"Vuelve a abrir"):
                gestion._send_shortage_purchase(db,ADMIN,dict(id=5,signature="anterior"))
            self.assertEqual(gestion._send_shortage_purchase(db,ADMIN,dict(id=5,signature="previa")),
                             dict(day=DAY,sent=1,total_cents=1400))
        put.assert_called_once_with(db,2,[(5,500,2800)],{5:250})
        send.assert_called_once_with(db,ADMIN,purchase,planned_lines=saved)

    def test_respuesta_si_sin_proveedor_no_inventa_un_vinculo(self):
        db=Mock()
        waste=dict(id=9,status="Aprobada",supplier_recognized=None,lot_id=4,cost_cents=600)
        with (patch.object(gestion,"_one",return_value=waste),
              patch.object(gestion,"_waste_supplier",return_value=None)):
            gestion._answer_waste_supplier(db,ADMIN,dict(id=9,previous=None,approve=True))
        self.assertEqual(db.execute.call_args.args[1][:4],(None,True,600,None))

    def test_cambiar_a_no_cancela_la_recepcion_pendiente(self):
        db=Mock()
        db.execute.side_effect=[Cursor(),Cursor(rows=[(2,)]),Cursor(),Cursor()]
        waste=dict(id=9,status="Aprobada",supplier_recognized=True,lot_id=4,cost_cents=600)
        with (patch.object(gestion,"_one",return_value=waste),
              patch.object(gestion,"_waste_supplier",return_value="Proveedor"),
              patch.object(gestion,"_sync_purchase_receipt_state") as sync,
              patch.object(gestion.inv,"business_day",return_value=DAY)):
            gestion._answer_waste_supplier(db,ADMIN,dict(id=9,previous=True,approve=False))
        sync.assert_called_once_with(db,2)
        self.assertIn("approved_m=0,received_m=0",db.execute.call_args_list[2].args[0])
        self.assertEqual(db.execute.call_args.args[1][:4],("Proveedor",False,600,DAY))

    def test_respuesta_de_merma_se_puede_corregir_de_no_a_si(self):
        db=Mock()
        waste=dict(id=9,status="Aprobada",supplier_recognized=None,supplier_name="Proveedor",lot_id=4,cost_cents=600)
        with (patch.object(gestion,"_one",side_effect=[waste,dict(waste,supplier_recognized=False)]),
              patch.object(gestion,"_waste_supplier",return_value="Proveedor"),
              patch.object(gestion,"_waste_replacement_exists",return_value=False),
              patch.object(gestion.inv,"business_day",return_value=DAY)):
            gestion._answer_waste_supplier(db,ADMIN,dict(id=9,previous=None,approve=False))
            self.assertEqual(db.execute.call_args.args[1][:4],("Proveedor",False,600,DAY))
            gestion._answer_waste_supplier(db,ADMIN,dict(id=9,previous=False,approve=True))
            self.assertEqual(db.execute.call_args.args[1][:4],("Proveedor",True,600,None))

    def test_reposicion_de_dos_unidades_se_agrega_a_68_sin_cargo(self):
        db=Mock()
        lines=[dict(id=3,item_id=5,qty_m=68000,unit_cents=100)]
        claims=[dict(id=9,item_id=5,supplier="proveedor",remaining_m=2000),
                dict(waste_id=7,item_id=5,supplier="Proveedor",remaining_m=1000),
                dict(id=10,item_id=5,supplier="Otro proveedor",remaining_m=2000)]
        with (patch.object(gestion,"_quoted_purchase",return_value=lines),
              patch.object(gestion,"_check_purchase_funds") as funds,
              patch.object(gestion,"_pending_replacements",return_value=claims),
              patch.object(gestion,"_sync_purchase_expense"),
              patch.object(gestion.inv,"business_day",return_value=DAY)):
            gestion._dispatch_purchase(db,ADMIN,PURCHASE)
        funds.assert_called_once_with(db,lines)
        delivered=list(db.executemany.call_args.args[1])
        self.assertEqual(delivered[0][3:5],(68000,100))
        additions=[call for call in db.execute.call_args_list if "replacement_for" in call.args[0]]
        self.assertEqual(len(additions),2)
        self.assertEqual(additions[0].args[1][:3],(5,"Proveedor",2000))
        self.assertEqual(additions[0].args[1][-3:],(9,PURCHASE["id"],None))
        self.assertEqual(additions[1].args[1][-3:],(None,PURCHASE["id"],7))

    def test_reembolso_solo_se_registra_una_vez_al_confirmarlo(self):
        db=Mock()
        issue=dict(id=9,receipt_id=7,decision=1,supplier_outcome="refund",refund_cents=None)
        receipt=dict(qty_m=10000,received_m=10000,approved_m=8000,unit_cents=400)
        with (patch.object(gestion,"_one",side_effect=[issue,receipt]),
              patch.object(gestion.inv,"business_day",return_value=DAY)):
            gestion._supplier_resolution(db,CAJA,dict(id=9,outcome="refund_received",cents=800,reference="Abono QA"))
        self.assertEqual(db.execute.call_args.args[1],(800,DAY,"Caja","Abono QA",9))
        with patch.object(gestion,"_one",return_value=dict(issue,refund_cents=800)):
            with self.assertRaisesRegex(ValueError,"cerrada"):
                gestion._supplier_resolution(db,CAJA,dict(id=9,outcome="refund_received",cents=800))
        self.assertEqual(db.execute.call_count,1)

    def test_midnight_blocks_edit_and_dispatch_of_a_prior_day(self):
        with patch.object(gestion.inv,"today",return_value="2026-11-28"):
            db=Mock()
            db.execute.return_value.fetchone.return_value=PURCHASE
            with self.assertRaisesRegex(ValueError,"00:00"):
                gestion._edit_purchase(db,ADMIN,{"id":2})
            with self.assertRaisesRegex(ValueError,"00:00"):
                gestion._send_purchase_list(db,ADMIN,{"day":DAY,"orders":[{"id":2,"version":2}]})
            db.execute.assert_called_once()

    def test_send_list_requires_current_versions_and_includes_draft_and_approved(self):
        db=Mock()
        db.execute.return_value=Cursor(rows=[dict(PURCHASE,status="Borrador"),dict(PURCHASE,id=3,status="Aprobada")])
        orders=[{"id":2,"version":2},{"id":3,"version":2}]
        with (
            patch.object(gestion.inv,"today",return_value=DAY),
            patch.object(gestion,"_dispatch_purchase") as dispatch,
        ):
            self.assertEqual(gestion._send_purchase_list(db,ADMIN,{"day":DAY,"orders":orders}),{"day":DAY,"sent":2})
            self.assertEqual([c.args[2]["id"] for c in dispatch.call_args_list],[2,3])
            dispatch.reset_mock()
            with self.assertRaisesRegex(ValueError,"lista del día cambió"):
                gestion._send_purchase_list(db,ADMIN,{"day":DAY,"orders":[dict(orders[0],version=1),orders[1]]})
            dispatch.assert_not_called()

    def test_edit_received_purchase_adds_only_extra_quantity_to_reception(self):
        db=Mock()
        previous=dict(id=3,item_id=5,qty_m=5000,unit_cents=100)
        reviewed=dict(id=7,item_id=5,qty_m=5000,approved_m=3000,decision=None)
        db.execute.side_effect=[Cursor(rows=[previous]),Cursor(rows=[reviewed]),Cursor(),Cursor(),Cursor(),Cursor()]
        with (
            patch.object(gestion,"_lines",return_value=[(5,8000,100)]),
            patch.object(gestion,"_supplier_quotes",return_value=None),
            patch.object(gestion,"budget",return_value={"available_cents":1000}),
            patch.object(gestion,"_sync_purchase_expense"),
        ):
            gestion._edit_sent_purchase(db,ADMIN,dict(PURCHASE,status="Recibida"),{"lines":[]},PURCHASE["supplier"])
        receipt=next(c.args[1] for c in db.execute.call_args_list if c.args[0].startswith("INSERT INTO g_receipts"))
        self.assertEqual(receipt[:5],(5,3,"Proveedor",3000,100))
        self.assertFalse(any("DELETE FROM g_receipts" in c.args[0] for c in db.execute.call_args_list))

    def test_supplier_prices_cannot_be_overridden_by_buyers(self):
        db=Mock()
        with self.assertRaises(PermissionError):
            gestion._supplier_price(db,ADMIN,{"item_id":5,"unit_cents":90})
        db.execute.assert_not_called()
        with patch.object(gestion,"_supplier_quotes",return_value={5:100}):
            gestion._check_supplier_quotes(db,"Proveedor",[(5,1000,100)])
            gestion._check_supplier_quotes(db,"Proveedor",[(5,1000,90)])
            with self.assertRaises(ValueError):
                gestion._check_supplier_quotes(db,"Proveedor",[(6,1000,100)])
            with self.assertRaises(ValueError):
                gestion._check_supplier_quotes(db,"Proveedor",[(5,1000,90)],{5:100})

    def test_denied_rejection_only_reopens_the_unapproved_quantities(self):
        db=Mock()
        issue=dict(id=1,receipt_id=7,closed=None)
        receipt=dict(item_id=5,line_id=3,supplier="Proveedor",qty_m=5000,approved_m=3000,unit_cents=100)
        with (
            patch.object(gestion,"_one",side_effect=[issue,receipt,(2,)]),
            patch.object(gestion.inv,"receive") as receive,
            patch.object(gestion.inv,"business_day",return_value=DAY),
            patch.object(gestion,"_sync_purchase_expense") as sync,
        ):
            gestion._resolve(db,CAJA,{"id":1,"approve":False,"resolution":"Revisar las unidades restantes"})
        receive.assert_not_called()
        self.assertEqual(db.execute.call_args_list[0].args[1][:5],(5,3,"Proveedor",2000,100))
        decision=next(c.args[1] for c in db.execute.call_args_list if c.args[0].startswith("UPDATE g_incidents"))
        self.assertFalse(decision[0])
        self.assertEqual(decision[4],DAY)
        sync.assert_called_once_with(db,2,"Caja")

    def test_admitted_rejection_does_not_create_a_receipt(self):
        db=Mock()
        with patch.object(gestion,"_one",side_effect=[{"id":1,"receipt_id":7,"closed":None},{"line_id":None}]):
            gestion._resolve(db,CAJA,{"id":1,"approve":True,"resolution":"Daño confirmado"})
        db.execute.assert_called_once()
        self.assertTrue(db.execute.call_args.args[1][0])

    def test_perdida_parcial_contabiliza_solo_rechazados_y_revierte_en_su_jornada(self):
        receipt=dict(id=8,receipt_id=4,qty_m=5000,received_m=4000,approved_m=3000,unit_cents=250,
                     item_name="Arroz",supplier="Proveedor",reason="Empaque dañado",actor="Recepción",
                     loss_day=DAY,created="2026-11-26T23:00:00",reversal_day=None,decision=None,
                     closed=None,purchase_expense_day="2026-11-26")
        loss,=gestion._receipt_loss_events(receipt)
        self.assertEqual((loss["code"],loss["day"],loss["cost_cents"],loss["committed_cents"]),
                         ("RC0004",DAY,250,250))
        self.assertEqual(gestion._receipt_loss_events(dict(receipt,received_m=3000)),[])
        admitted,=gestion._receipt_loss_events(dict(receipt,decision=1,closed="2026-11-28T13:00:00"))
        self.assertEqual((admitted["cost_cents"],admitted["committed_cents"]),(250,0))
        rejected,reversal=gestion._receipt_loss_events(dict(receipt,decision=0,closed="2026-11-28T13:00:00",
            reversal_day="2026-11-29",resolution="Verificar",closer="Caja"))
        self.assertEqual((rejected["cost_cents"],reversal["day"],reversal["cost_cents"]),(250,"2026-11-29",-250))

    def test_cotizacion_insuficiente_bloquea_aprobacion_y_envio(self):
        db=Mock()
        purchase=dict(PURCHASE,status="Borrador")
        lines=[dict(item_id=5,id=1,qty_m=5000,unit_cents=100)]
        db.execute.return_value=Cursor(rows=lines)
        with (
            patch.object(gestion,"_one",return_value=purchase),
            patch.object(gestion.inv,"today",return_value=DAY),
            patch.object(gestion,"budget",return_value={"available_cents":499}),
        ):
            with self.assertRaisesRegex(ValueError,"Saldo insuficiente"):
                gestion._decide(db,ADMIN,{"id":2,"approve":True})
            with self.assertRaisesRegex(ValueError,"Saldo insuficiente"):
                gestion._dispatch_purchase(db,ADMIN,purchase)
        db.executemany.assert_not_called()
        self.assertTrue(all(call.args[0].startswith("SELECT") for call in db.execute.call_args_list))

    def test_presupuesto_reserva_rechazo_pendiente_y_cuenta_otros_gastos_una_vez(self):
        db=Mock()
        receipt=dict(qty_m=5000,approved_m=3000,unit_cents=100,line_id=3,physical=3000,pending_issue=1)
        db.execute.return_value=Cursor(rows=[receipt])
        with patch.object(gestion,"_one",side_effect=[(0,),(150,)]),patch.object(gestion.inv,"net_sales",return_value=1000):
            result=gestion.budget(db)
        self.assertEqual((result["spent_cents"],result["committed_cents"],result["available_cents"]),(300,200,350))
        self.assertEqual(gestion._receipt_cost(dict(receipt,pending_issue=0)),(300,0))

    def test_boleta_automatica_se_actualiza_al_cerrar_el_rechazo(self):
        db=Mock()
        requested=dict(qty_m=5000,approved_m=None,unit_cents=100,line_id=3,pending_issue=0)
        db.execute.side_effect=[Cursor(),Cursor(rows=[requested])]
        with patch.object(gestion,"_insert_cash_expense") as insert:
            gestion._sync_purchase_expense(db,2,"Caja",day=DAY)
        insert.assert_called_once_with(db,DAY,"Mercado","","Compra enviada · OC0002",500,"Caja",purchase_id=2)
        db.execute.side_effect=[Cursor(dict(id=9,cents=500,void_at=None)),
                                Cursor(rows=[dict(requested,approved_m=3000)]),Cursor()]
        gestion._sync_purchase_expense(db,2,"Caja")
        self.assertEqual(db.execute.call_args.args[1],(300,9))
