"""Compras, recepciones, alertas y supervisión del inventario de Juniors.

El servidor abre una transacción de escritura por acción o ciclo de mantenimiento.
Las cantidades se almacenan en milésimas y los importes en céntimos de sol.
"""

from datetime import date, datetime, timedelta, timezone
from collections import defaultdict
from fractions import Fraction
from math import lcm
import hashlib
import json
import re

import inventario as inv


LIMA = timezone(timedelta(hours=-5))
MAX_CENTS = 10**11
PURCHASE_ROLES = ("admin", "caja")
WASTE_ROLES = ("admin", "area")


def stamp():
    return datetime.now(LIMA).isoformat(timespec="seconds")


def _text(value, label, limit=220, *, optional=False):
    if not isinstance(value, str) or len(value.strip()) > limit or (not value.strip() and not optional):
        raise ValueError(f"Comprueba el campo «{label}» (máximo {limit} caracteres).")
    return value.strip()


def _int(value, label, minimum=0, maximum=MAX_CENTS):
    if isinstance(value, bool) or not re.fullmatch(r"[0-9]{1,15}", str(value)):
        raise ValueError(f"Introduce un número entero válido en «{label}».")
    n = int(value)
    if not minimum <= n <= maximum:
        raise ValueError(f"El valor de «{label}» está fuera del intervalo permitido.")
    return n


def _flag(p):
    if type(p.get("approve")) is not bool:
        raise ValueError("Selecciona aprobar o rechazar.")
    return p["approve"]


def _one(db, sql, *args):
    row = db.execute(sql, args).fetchone()
    if row is None:
        raise ValueError("No se encontró el registro solicitado.")
    return row


def _item(db, item_id):
    return _one(db, "SELECT * FROM inv_items WHERE id=?", _int(item_id, "insumo", 1))


def _require(user, *roles):
    if user["role"] not in roles:
        raise PermissionError("Tu rol no permite realizar esta operación.")


def _accessible(user, area, db=None):
    if user["role"] in ("area","atencion"):
        return area in inv.inventory_access_areas(user,db)
    return True


def _amount(qty_m, unit_cents):
    # Redondeo comercial al céntimo en cada renglón.
    return (qty_m * unit_cents + 500) // 1000


def _cap_line(qty_m, unit_cents):
    if _amount(qty_m, unit_cents) > MAX_CENTS:
        raise ValueError("El importe de la línea supera el máximo admitido.")


def _price(db, item_id):
    row = db.execute("""SELECT TOP (1) unit_cents FROM g_receipts WHERE item_id=? AND approved_m>0 AND replacement_for IS NULL AND replacement_waste_id IS NULL
                        ORDER BY reviewed_at DESC,id DESC""", (item_id,)).fetchone()
    return row[0] if row else 0


def _receipt_cost(receipt):
    if receipt["approved_m"] is None:
        return 0,_amount(receipt["qty_m"],receipt["unit_cents"]) if receipt["line_id"] is not None else 0
    spent=_amount(receipt["approved_m"],receipt["unit_cents"])
    pending=(receipt["qty_m"]-receipt["approved_m"]) if receipt["line_id"] is not None and receipt["pending_issue"] else 0
    return spent,_amount(pending,receipt["unit_cents"])


def budget(db):
    opening = _one(db, "SELECT opening_cents FROM g_settings WHERE id=1")[0]
    sales = inv.net_sales(db)
    spent = committed = issued = 0
    for r in db.execute("""SELECT r.qty_m,r.approved_m,r.received_m,r.unit_cents,r.line_id,
                           l.physical+COALESCE((SELECT SUM(part.physical) FROM inv_lots part WHERE part.source_lot_id=l.id),0) AS physical,
                           i.supplier_outcome,i.refund_cents,
                           CASE WHEN i.id IS NOT NULL AND i.closed IS NULL THEN 1 ELSE 0 END AS pending_issue
                           FROM g_receipts r LEFT JOIN inv_lots l ON r.lot_id=l.id
                           LEFT JOIN g_incidents i ON i.receipt_id=r.id"""):
        accepted,pending=_receipt_cost(r)
        spent+=accepted
        committed+=pending
        if dict(r).get("supplier_outcome"):
            spent+=_amount(_rejected_qty(r),r["unit_cents"])-(r["refund_cents"] or 0)
        if r["approved_m"] is not None and r["physical"] is not None:
            issued+=_amount(r["approved_m"]-r["physical"],r["unit_cents"])
    other=_one(db,"SELECT COALESCE(SUM(cents),0) FROM cash_expenses WHERE purchase_id IS NULL AND void_at IS NULL")[0]
    return dict(opening_cents=opening, sales_cents=sales, spent_cents=spent,
                committed_cents=committed, other_expenses_cents=other, available_cents=opening+sales-spent-committed-other,
                issues_cents=issued)


def _receipt(db, user, p):
    _require(user, "admin", "recepcion")
    item = _item(db, p.get("item_id"))
    supplier = _text(p.get("supplier"), "proveedor", 100)
    quantity = inv.item_quantity(item["name"],p.get("qty"),unit=item["unit"],item=item)
    cost = _int(p.get("unit_cents", 0), "precio unitario")
    _cap_line(quantity, cost)
    cur = db.execute("""INSERT INTO g_receipts(item_id,supplier,qty_m,unit_cents,created,actor) OUTPUT INSERTED.id
                        VALUES(?,?,?,?,?,?)""", (item["id"], supplier, quantity, cost, stamp(), user["name"]))
    return cur.lastrowid


def _receive(db, user, p):
    _require(user, "admin", "recepcion")
    r = dict(_one(db, """SELECT r.*,l.chicken_breast,l.chicken_leg FROM g_receipts r
                          LEFT JOIN g_lines l ON l.id=r.line_id WHERE r.id=?""", _int(p.get("id"), "recepción", 1)))
    if r["approved_m"] is not None:
        raise ValueError("Esta recepción ya fue revisada.")
    if "version" in p and _int(p["version"],"versión",1)!=r["version"]:
        raise ValueError("La hoja de compra cambió. Actualiza la recepción antes de revisarla.")
    item = _item(db,r["item_id"])
    piece=r.get("piece_milli")
    if piece:
        item=dict(item,display_unit=item["display_unit"] or "piezas",display_unit_milli=piece)
    approved = inv.item_quantity(item["name"],p.get("approved"),"Cantidad aprobada",unit=item["unit"],item=item,
                                 minimum=0,previous=r["qty_m"])
    # En la interfaz anterior se conocía el total de la diferencia, sin su desglose.
    received = inv.item_quantity(item["name"],p["received"],"Cantidad entregada",unit=item["unit"],item=item,
                                 minimum=0,previous=r["qty_m"]) if "received" in p else None
    if received is not None and approved > received:
        raise ValueError("La cantidad aprobada supera la entregada por el proveedor.")
    if approved > r["qty_m"]:
        raise ValueError("La cantidad aprobada supera la cantidad prevista.")
    partial = approved < r["qty_m"] or (received is not None and received != approved)
    reason = _text(p.get("reason", ""), "motivo de inconformidad", 500, optional=not partial)
    lot_id = None
    cuts=p.get("chicken_cuts")
    if cuts is not None and (not isinstance(cuts,dict) or not approved or piece):
        raise ValueError("Indica los cortes solo para una cantidad de pollo aprobada.")
    if approved and r.get("chicken_breast") is not None:
        if cuts is None and approved==r["qty_m"]:
            cuts={"pecho":r["chicken_breast"],"pierna":r["chicken_leg"]}
        cuts=cuts or {}
        breast=inv._scaled(cuts.get("pecho",0),1,"Cuartos de pecho",low=0,high=r["chicken_breast"])
        leg=inv._scaled(cuts.get("pierna",0),1,"Cuartos de pierna",low=0,high=r["chicken_leg"])
        if (breast+leg)*1000!=approved:
            raise ValueError("Los cuartos de pecho y pierna deben sumar la cantidad aprobada.")
        cuts={"pecho":breast,"pierna":leg}
    if approved:
        lot_id = inv.receive(db,user,r["item_id"],approved,p.get("expiry") or None,
                             "Recepción aprobada", f"RC{r['id']:04d}",**({"piece_milli":piece} if piece else {}))
        if cuts is not None:
            inv._classify_chicken_cuts(db,user,lot_id,cuts)
    at = stamp()
    db.execute("""UPDATE g_receipts SET approved_m=?,received_m=?,reason=?,lot_id=?,reviewed_at=?,reviewer=?,
                  version=version+1 WHERE id=?""",
               (approved, received, reason, lot_id, at, user["name"], r["id"]))
    if p.get("supplier_lot"):
        supplier_lot = _text(p["supplier_lot"], "lote del proveedor", 100)
        db.execute("UPDATE g_receipts SET supplier_lot=? WHERE id=?", (supplier_lot,r["id"]))
    if r.get("replacement_for") or r.get("replacement_waste_id"):
        db.execute("UPDATE g_receipts SET replacement_day=? WHERE id=?", (inv.business_day(db),r["id"]))
        _sync_purchase_receipt_state(db,r["replacement_purchase_id"])
        return r["id"]
    if partial:
        db.execute("INSERT INTO g_incidents(receipt_id,created,loss_day) VALUES(?,?,?)",
                   (r["id"], at, inv.business_day(db)))
    if r["line_id"]:
        purchase = _one(db, "SELECT purchase_id FROM g_lines WHERE id=?", r["line_id"])[0]
        _sync_purchase_receipt_state(db,purchase)
        _sync_purchase_expense(db,purchase,user["name"])
    return r["id"]


def _sync_purchase_receipt_state(db,purchase_id):
    db.execute("""UPDATE g_purchases SET version=version+1,status=CASE WHEN EXISTS (
                    SELECT 1 FROM g_receipts r JOIN g_lines l ON r.line_id=l.id
                    WHERE l.purchase_id=g_purchases.id AND r.approved_m IS NULL
                  ) OR EXISTS (
                    SELECT 1 FROM g_receipts WHERE replacement_purchase_id=g_purchases.id AND approved_m IS NULL
                  ) THEN 'Enviada' ELSE 'Recibida' END WHERE id=?""",(purchase_id,))


def _resolve(db, user, p):
    _require(user, "admin","caja")
    issue = _one(db, "SELECT * FROM g_incidents WHERE id=?", _int(p.get("id"), "inconformidad", 1))
    if issue["closed"]:
        raise ValueError("La inconformidad ya está resuelta.")
    admit = _flag(p) if "approve" in p else True
    resolution = _text(p.get("resolution"), "motivo de la decisión", 500)
    at=stamp()
    receipt=_one(db,"SELECT * FROM g_receipts WHERE id=?",issue["receipt_id"])
    if not admit:
        remaining=receipt["qty_m"]-receipt["approved_m"]
        if remaining:
            piece=dict(receipt).get("piece_milli")
            if piece:
                db.execute("""INSERT INTO g_receipts(item_id,line_id,supplier,qty_m,unit_cents,created,actor,piece_milli)
                              VALUES(?,?,?,?,?,?,?,?)""",(receipt["item_id"],receipt["line_id"],receipt["supplier"],
                              remaining,receipt["unit_cents"],at,user["name"],piece))
            else:
                db.execute("""INSERT INTO g_receipts(item_id,line_id,supplier,qty_m,unit_cents,created,actor)
                              VALUES(?,?,?,?,?,?,?)""",(receipt["item_id"],receipt["line_id"],receipt["supplier"],
                              remaining,receipt["unit_cents"],at,user["name"]))
    db.execute("UPDATE g_incidents SET decision=?,resolution=?,closed=?,closer=?,reversal_day=? WHERE id=?",
               (admit,resolution,at,user["name"],None if admit else inv.business_day(db),issue["id"]))
    if receipt["line_id"]:
        purchase=_one(db,"SELECT purchase_id FROM g_lines WHERE id=?",receipt["line_id"])[0]
        _sync_purchase_receipt_state(db,purchase)
        _sync_purchase_expense(db,purchase,user["name"])
    return issue["id"]


def _rejected_qty(receipt):
    expected, received, approved = receipt["qty_m"], receipt["received_m"], receipt["approved_m"]
    if received is None:
        received = expected if approved == 0 else approved
    return max(0,min(expected,received)-approved)


def _supplier_resolution(db, user, p):
    _require(user,"admin","caja")
    issue = _one(db,"SELECT * FROM g_incidents WHERE id=?",_int(p.get("id"),"solicitud",1))
    action = p.get("outcome")
    if issue["decision"] == 0 or issue["refund_cents"] is not None:
        raise ValueError("La solicitud ya fue cerrada.")
    receipt = _one(db,"SELECT * FROM g_receipts WHERE id=?",issue["receipt_id"])
    if action == "refund_received":
        if issue["supplier_outcome"] != "refund":
            raise ValueError("Primero registra que el proveedor ofreció el reembolso.")
        limit = _amount(_rejected_qty(receipt),receipt["unit_cents"])
        amount = _int(p.get("cents"),"importe recibido",1,limit)
        reference = _text(p.get("reference",""),"referencia del reembolso",120,optional=True)
        db.execute("""UPDATE g_incidents SET refund_cents=?,refund_day=?,refund_actor=?,refund_reference=?
                      WHERE id=?""",(amount,inv.business_day(db),user["name"],reference,issue["id"]))
        return issue["id"]
    if issue["supplier_outcome"] or action not in ("replacement","refund","declined"):
        raise ValueError("Esta solicitud ya tiene una respuesta del proveedor o la opción es inválida.")
    if action != "declined" and not _rejected_qty(receipt):
        raise ValueError("Esta solicitud no contiene unidades rechazadas dentro de la cantidad pedida.")
    note = _text(p.get("resolution"),"respuesta del proveedor",500)
    db.execute("""UPDATE g_incidents SET supplier_outcome=?,decision=1,resolution=?,closed=?,closer=?
                  WHERE id=?""",(action,note,stamp(),user["name"],issue["id"]))
    if receipt["line_id"]:
        purchase_id = _one(db,"SELECT purchase_id FROM g_lines WHERE id=?",receipt["line_id"])[0]
        _sync_purchase_expense(db,purchase_id,user["name"])
    return issue["id"]


def _pending_replacements(db):
    result = []
    for row in db.execute("""SELECT i.id,r.item_id,r.supplier,r.qty_m,r.received_m,r.approved_m,r.piece_milli,
                    COALESCE(SUM(CASE WHEN x.approved_m IS NULL THEN x.qty_m ELSE x.approved_m END),0) AS assigned
                FROM g_incidents i JOIN g_receipts r ON r.id=i.receipt_id
                LEFT JOIN g_receipts x ON x.replacement_for=i.id
                WHERE i.supplier_outcome='replacement'
                GROUP BY i.id,r.item_id,r.supplier,r.qty_m,r.received_m,r.approved_m,r.piece_milli ORDER BY i.id"""):
        qty = _rejected_qty(row)-row["assigned"]
        if qty>0:
            result.append(dict(row,remaining_m=qty))
    for row in db.execute("""SELECT w.id AS waste_id,w.item_id,w.supplier_name AS supplier,l.piece_milli,
                    w.qty_m-COALESCE(SUM(COALESCE(r.approved_m,r.qty_m)),0) AS remaining_m
                FROM g_wastes w LEFT JOIN g_receipts r ON r.replacement_waste_id=w.id LEFT JOIN inv_lots l ON l.id=w.lot_id
                WHERE w.status=N'Aprobada' AND w.supplier_recognized=1 AND w.supplier_name IS NOT NULL
                GROUP BY w.id,w.item_id,w.supplier_name,w.qty_m,l.piece_milli ORDER BY w.id"""):
        if row["remaining_m"]>0:
            result.append(dict(row))
    return result


def _supplier_phone(value):
    phone = re.sub(r"[\s().-]", "", _text(value, "WhatsApp", 40))
    if re.fullmatch(r"9[0-9]{8}", phone):
        phone = "51" + phone
    phone = phone.removeprefix("+").removeprefix("00")
    if not re.fullmatch(r"[1-9][0-9]{7,14}", phone):
        raise ValueError("Escribe el número de WhatsApp con su código de país.")
    return phone


def _upsert_supplier_contact(db, supplier, phone):
    if not db.execute("UPDATE g_supplier_contacts SET whatsapp=? WHERE LOWER(supplier)=LOWER(?)",
                      (phone, supplier)).rowcount:
        db.execute("INSERT INTO g_supplier_contacts(supplier,whatsapp) VALUES(?,?)", (supplier, phone))


def _supplier_area_json(areas):
    names=set(areas)
    return json.dumps([area for area in inv.INVENTORY_AREAS if area in names]+
                      sorted(names.difference(inv.INVENTORY_AREAS)),ensure_ascii=False)


def _save_supplier(db, user, p):
    _require(user, "admin")
    supplier = _text(p.get("supplier"), "proveedor", 100)
    phone = _supplier_phone(p.get("whatsapp"))
    from acceso import _email
    email = _email({"email":p["account_email"]}) if p.get("account_email") else None
    areas = p.get("areas", [])
    if not isinstance(areas,list):
        raise ValueError("Selecciona áreas válidas para el proveedor.")
    encoded = _supplier_area_json(inv._item_area(area,db) for area in areas)
    original = p.get("original")
    previous = _text(original,"proveedor original",100) if original is not None else ""
    duplicate = db.execute("SELECT supplier FROM g_supplier_contacts WHERE LOWER(supplier)=LOWER(?)",(supplier,)).fetchone()
    if duplicate and duplicate[0].lower()!=previous.lower():
        raise ValueError("Ya existe un proveedor con ese nombre. Puedes editarlo en el catálogo.")
    if not previous:
        db.execute("INSERT INTO g_supplier_contacts(supplier,whatsapp,areas,account_email) VALUES(?,?,?,?)",(supplier,phone,encoded,email))
        return
    if not db.execute("UPDATE g_supplier_contacts SET supplier=?,whatsapp=?,areas=?,account_email=? WHERE supplier=?",
                      (supplier,phone,encoded,email,previous)).rowcount:
        raise ValueError("El proveedor cambió. Actualiza el catálogo y vuelve a intentarlo.")
    if supplier != previous:
        db.execute("UPDATE g_purchases SET supplier=? WHERE LOWER(supplier)=LOWER(?)",(supplier,previous))
        db.execute("UPDATE g_receipts SET supplier=? WHERE LOWER(supplier)=LOWER(?)",(supplier,previous))
        db.execute("UPDATE g_wastes SET supplier_name=? WHERE LOWER(supplier_name)=LOWER(?)",(supplier,previous))


def supplier_portal(db,user):
    _require(user,"proveedor")
    profile=db.execute("SELECT catalog_id,supplier,areas FROM g_supplier_contacts WHERE account_email=?",(user["email"],)).fetchone()
    if not profile:
        return {"supplier_profile":None,"supplier_items":[]}
    areas=json.loads(profile["areas"])
    items=[dict(row) for row in db.execute("""SELECT i.id,i.name,i.unit,i.area,p.unit_cents,p.item_id AS catalog_item_id
        FROM inv_items i LEFT JOIN g_supplier_prices p ON p.item_id=i.id AND p.catalog_id=?
        ORDER BY i.name""",(profile["catalog_id"],)) if row["area"] in areas]
    return {"supplier_profile":dict(profile),"supplier_items":items}


def _supplier_price(db,user,p):
    portal=supplier_portal(db,user)
    item_id=_int(p.get("item_id"),"insumo",1)
    if not any(i["id"]==item_id for i in portal["supplier_items"]):
        raise PermissionError("Este insumo no pertenece al catálogo autorizado para tu cuenta.")
    catalog_id=portal["supplier_profile"]["catalog_id"]
    if p.get("remove") is True:
        db.execute("DELETE FROM g_supplier_prices WHERE catalog_id=? AND item_id=?",(catalog_id,item_id))
        return item_id
    cost=_int(p.get("unit_cents"),"precio unitario",1)
    _cap_line(1000,cost)
    updated=stamp()
    if not db.execute("UPDATE g_supplier_prices SET unit_cents=?,updated_at=? WHERE catalog_id=? AND item_id=?",
                      (cost,updated,catalog_id,item_id)).rowcount:
        db.execute("INSERT INTO g_supplier_prices(catalog_id,item_id,unit_cents,updated_at) VALUES(?,?,?,?)",
                   (catalog_id,item_id,cost,updated))
    return item_id


def _register_supplier_items(db,user,p):
    _require(user,"admin")
    supplier=_text(p.get("supplier"),"proveedor",100)
    contact=_one(db,"SELECT catalog_id,areas FROM g_supplier_contacts WHERE LOWER(supplier)=LOWER(?)",supplier)
    catalog_id=contact["catalog_id"]
    areas=json.loads(contact["areas"])
    entries=p.get("items")
    if not isinstance(entries,list) or not 1<=len(entries)<=500:
        raise ValueError("Selecciona al menos un insumo para registrar.")
    checked={}
    initial_areas=set()
    for entry in entries:
        if not isinstance(entry,dict):
            raise ValueError("Revisa los insumos seleccionados.")
        item=_item(db,entry.get("item_id"))
        item_id=item["id"]
        if areas and item["area"] not in areas:
            raise ValueError("El insumo pertenece a un área fuera del catálogo de este proveedor.")
        initial_areas.add(item["area"])
        if item_id in checked or db.execute("SELECT 1 FROM g_supplier_prices WHERE catalog_id=? AND item_id=?",(catalog_id,item_id)).fetchone():
            raise ValueError("Un insumo ya figura en el catálogo. Actualiza la lista antes de continuar.")
        price=entry.get("unit_cents")
        checked[item_id]=None if price is None else _int(price,"precio inicial",1)
    at=stamp()
    db.executemany("INSERT INTO g_supplier_prices(catalog_id,item_id,unit_cents,updated_at) VALUES(?,?,?,?)",
                   ((catalog_id,item_id,price,at) for item_id,price in checked.items()))
    if not areas:
        db.execute("UPDATE g_supplier_contacts SET areas=? WHERE catalog_id=?",
                   (_supplier_area_json(initial_areas),catalog_id))
    return catalog_id


def _supplier_quotes(db,supplier):
    if not supplier:
        return None
    contact=db.execute("SELECT catalog_id,areas FROM g_supplier_contacts WHERE LOWER(supplier)=LOWER(?)",(supplier,)).fetchone()
    if not contact:
        return None
    areas=json.loads(contact["areas"])
    return {row["item_id"]:row["unit_cents"] for row in db.execute("""SELECT p.item_id,p.unit_cents,i.area
        FROM g_supplier_prices p JOIN inv_items i ON i.id=p.item_id WHERE p.catalog_id=?""",(contact["catalog_id"],)) if row["area"] in areas}


def _check_supplier_quotes(db,supplier,lines,locked=None):
    prices=_supplier_quotes(db,supplier)
    if prices is None:
        return
    locked=locked or {}
    for item_id,_,cost in lines:
        if item_id in locked and cost!=locked[item_id] or item_id not in locked and item_id not in prices:
            raise ValueError("Usa los insumos ofrecidos por el proveedor y conserva los precios de las líneas ya enviadas.")


def _save_supplier_whatsapp(db, user, p):
    _require(user, "admin", "recepcion")
    incident_id = _int(p.get("id"), "solicitud", 1)
    phone = _supplier_phone(p.get("whatsapp"))
    supplier = _one(db, """SELECT LTRIM(RTRIM(r.supplier)) FROM g_incidents i
                           JOIN g_receipts r ON r.id=i.receipt_id WHERE i.id=?""", incident_id)[0]
    _upsert_supplier_contact(db, supplier, phone)
    return incident_id


def _reserve_waste(db, waste_id, plan):
    for lot_id, amount, _ in plan:
        db.execute("UPDATE inv_lots SET reserved=reserved+? WHERE id=?", (amount,lot_id))
        db.execute("INSERT INTO g_waste_lots(waste_id,lot_id,amount) VALUES(?,?,?)", (waste_id,lot_id,amount))


def reserve_pending_wastes(db):
    pending=db.execute("SELECT id,item_id,qty_m,lot_id FROM g_wastes WHERE status='Pendiente' ORDER BY id").fetchall()
    for waste in pending:
        plan=inv._plan(db,waste["item_id"],waste["qty_m"],waste["lot_id"],allow_partial=True)
        _reserve_waste(db,waste["id"],plan)


def _waste(db, user, p):
    _require(user, *WASTE_ROLES)
    item = _item(db, p.get("item_id"))
    if not _accessible(user, item["area"],db):
        raise PermissionError("El insumo pertenece a otra área.")
    if p.get("lot_id") in (None,""):
        raise ValueError("Selecciona el lote afectado.")
    lot_id = _int(p["lot_id"], "lote", 1)
    if isinstance(p.get("qty"),dict) and p["qty"].get("piece") is True:
        lot=_one(db,"SELECT piece_milli FROM inv_lots WHERE id=?",lot_id)
        if not lot["piece_milli"]:
            raise ValueError("El lote no tiene un peso por pieza registrado.")
        item=dict(item,display_unit=item["display_unit"] or "piezas",display_unit_milli=lot["piece_milli"])
    amount=inv.item_quantity(item["name"],p.get("qty"),unit=item["unit"],item=item)
    source_id,quantity=inv.porciones.resolve(db,item["id"],amount)
    reason = _text(p.get("reason"), "motivo de la merma", 500)
    at = stamp()
    calendar_today = at[:10]
    try:
        occurred = date.fromisoformat(p.get("occurred_on",calendar_today)).isoformat()
    except (ValueError,TypeError):
        raise ValueError("Introduce una fecha válida para la merma.") from None
    if occurred > calendar_today and occurred != inv.business_day(db):
        raise ValueError("Selecciona hoy, una fecha anterior o la fecha de la jornada activa.")
    plan=inv._plan(db,source_id,quantity,lot_id)
    cur = db.execute("""INSERT INTO g_wastes(item_id,lot_id,qty_m,reason,created,actor,status,occurred_on) OUTPUT INSERTED.id
                        VALUES(?,?,?,?,?,?,'Pendiente',?)""", (source_id,lot_id,quantity,reason,at,user["name"],occurred))
    _reserve_waste(db,cur.lastrowid,plan)
    return cur.lastrowid


def _review_waste(db, user, p):
    _require(user, "admin")
    waste = _one(db,"SELECT * FROM g_wastes WHERE id=?", _int(p.get("id"), "merma", 1))
    if waste["status"] != "Pendiente":
        raise ValueError("La merma ya fue revisada.")
    approve = _flag(p)
    reserved=db.execute("SELECT lot_id,amount FROM g_waste_lots WHERE waste_id=?", (waste["id"],)).fetchall()
    reason="Merma: "+waste["reason"]
    ref=f"ME{waste['id']:04d}"
    remaining=waste["qty_m"]-sum(part["amount"] for part in reserved)
    losses = defaultdict(int)
    if approve and remaining:
        for lot_id, amount, _ in inv.withdraw(db,user,waste["item_id"],remaining,reason,ref,waste["lot_id"]):
            losses[lot_id] += amount
    for part in reserved:
        lot_id,amount=part["lot_id"],part["amount"]
        db.execute("UPDATE inv_lots SET reserved=reserved-? WHERE id=?", (amount,lot_id))
        if approve:
            inv._move(db,user,lot_id,-amount,reason,ref)
            losses[lot_id] += amount
    cost = _waste_lot_cost(db, losses) if approve else None
    if approve and cost is None:
        if p.get("cost_cents") is None:
            raise ValueError("Este lote carece de costo de compra. Indica el costo total de la merma para aprobarla.")
        cost = _int(p["cost_cents"], "costo total de la merma")
    day = inv.business_day(db) if approve else None
    db.execute("DELETE FROM g_waste_lots WHERE waste_id=?", (waste["id"],))
    db.execute("UPDATE g_wastes SET status=?,reviewed_at=?,reviewer=?,cost_cents=?,expense_day=? WHERE id=?",
               ("Aprobada" if approve else "Rechazada",stamp(),user["name"],cost,day,waste["id"]))
    return waste["id"]


def _waste_supplier(db,lot_id):
    row=db.execute("""SELECT TOP (1) r.supplier FROM inv_lots l JOIN g_receipts r
                      ON r.lot_id=COALESCE(l.source_lot_id,l.id) WHERE l.id=? ORDER BY r.id DESC""",(lot_id,)).fetchone()
    return row[0] if row else None


def _answer_waste_supplier(db,user,p):
    _require(user,"admin")
    waste=_one(db,"SELECT * FROM g_wastes WHERE id=?",_int(p.get("id"),"merma",1))
    if waste["status"]!="Aprobada":
        raise ValueError("Primero aprueba la merma.")
    recognized=_flag(p)
    if waste["supplier_recognized"]!=p.get("previous"):
        raise ValueError("La respuesta cambió. Actualiza el reporte.")
    if recognized==waste["supplier_recognized"]:
        return waste["id"]
    supplier=_waste_supplier(db,waste["lot_id"])
    if not recognized and waste["cost_cents"] is None:
        cost=_int(p.get("cost_cents"),"costo total de la merma")
    else:
        cost=waste["cost_cents"]
    if not recognized and waste["supplier_recognized"]:
        if db.execute("SELECT 1 FROM g_receipts WHERE replacement_waste_id=? AND approved_m>0",(waste["id"],)).fetchone():
            raise ValueError("Ya ingresaron unidades de la reposición al inventario.")
        pending=list(db.execute("""SELECT DISTINCT replacement_purchase_id FROM g_receipts
            WHERE replacement_waste_id=? AND approved_m IS NULL""",(waste["id"],)))
        if pending:
            db.execute("""UPDATE g_receipts SET approved_m=0,received_m=0,reviewed_at=?,reviewer=?,
                reason=N'Reposición cancelada por cambio de respuesta del proveedor',version=version+1
                WHERE replacement_waste_id=? AND approved_m IS NULL""",(stamp(),user["name"],waste["id"]))
            for purchase_id, in pending:
                _sync_purchase_receipt_state(db,purchase_id)
    db.execute("""UPDATE g_wastes SET supplier_name=?,supplier_recognized=?,cost_cents=?,expense_day=?,
                  supplier_answered_at=?,supplier_answered_by=? WHERE id=?""",
               (supplier,recognized,cost,None if recognized else inv.business_day(db),stamp(),user["name"],waste["id"]))
    return waste["id"]


def _waste_replacement_exists(db,waste_id):
    return bool(db.execute("SELECT 1 FROM g_receipts WHERE replacement_waste_id=? AND ISNULL(approved_m,-1)<>0",(waste_id,)).fetchone())


def _undo_waste(db,user,p):
    _require(user,"admin")
    waste=_one(db,"SELECT * FROM g_wastes WHERE id=?",_int(p.get("id"),"merma",1))
    if waste["status"]!="Aprobada" or _waste_replacement_exists(db,waste["id"]):
        raise ValueError("Solo se puede deshacer una aprobación sin reposiciones enviadas.")
    ref=inv.public("ME",waste["id"])
    plan=db.execute("""SELECT m.lot_id,SUM(-m.delta) AS amount,l.expiry FROM inv_moves m
                    JOIN inv_lots l ON l.id=m.lot_id WHERE m.ref=?
                    AND (m.reason LIKE N'Merma: %' OR m.reason=N'Reversión de aprobación de merma')
                    GROUP BY m.lot_id,l.expiry HAVING SUM(-m.delta)>0""",(ref,)).fetchall()
    if sum(amount for _,amount,_ in plan)!=waste["qty_m"]:
        raise ValueError("Faltan movimientos del lote original para revertir la merma.")
    for lot,amount,_ in plan:
        inv._move(db,user,lot,amount,"Reversión de aprobación de merma",ref)
    _reserve_waste(db,waste["id"],plan)
    db.execute("""UPDATE g_wastes SET status='Pendiente',reviewed_at=NULL,reviewer=NULL,expense_day=NULL,
                  supplier_recognized=NULL,supplier_name=NULL,supplier_answered_at=NULL,supplier_answered_by=NULL
                  WHERE id=?""",(waste["id"],))
    return waste["id"]


def _waste_lot_cost(db, losses):
    if not losses:
        return None
    value = Fraction(0)
    for lot_id, amount in losses.items():
        row = db.execute("""SELECT TOP (1) r.approved_m,r.unit_cents,m.delta AS entered_m
                            FROM inv_lots l JOIN g_receipts r ON r.lot_id=COALESCE(l.source_lot_id,l.id)
                            JOIN inv_moves m ON m.lot_id=r.lot_id
                            WHERE l.id=? AND r.approved_m>0 AND r.unit_cents>0 AND m.delta>0
                              AND m.reason=N'Recepción aprobada' ORDER BY m.id,r.id""", (lot_id,)).fetchone()
        if row is None:
            return None
        # La recepción puede cotizarse en una unidad distinta de la del lote compartido.
        value += Fraction(_amount(row["approved_m"], row["unit_cents"]) * amount, row["entered_m"])
    return int(value + Fraction(1, 2))


def register_existing_waste_costs(db):
    for row in db.execute("SELECT id FROM g_wastes WHERE status=N'Aprobada' AND cost_cents IS NULL"):
        losses = dict(db.execute("""SELECT lot_id,SUM(-delta) FROM inv_moves
                                   WHERE ref=? AND delta<0 AND reason LIKE N'Merma: %' GROUP BY lot_id""",
                                 (inv.public("ME",row["id"]),)))
        cost = _waste_lot_cost(db, losses)
        if cost is not None:
            db.execute("UPDATE g_wastes SET cost_cents=? WHERE id=?", (cost,row["id"]))


def _set_waste_cost(db, user, p):
    _require(user, "admin")
    waste_id = _int(p.get("id"), "merma", 1)
    cost = _int(p.get("cost_cents"), "costo de la merma")
    if not db.execute("""UPDATE g_wastes SET cost_cents=?
                         WHERE id=? AND status=N'Aprobada' AND cost_cents IS NULL""", (cost,waste_id)).rowcount:
        raise ValueError("Solo puedes completar el costo pendiente de una merma aprobada.")
    return waste_id


def _lines(db, rows, previous=None, weights=None, cuts=None):
    if not isinstance(rows, list) or not rows:
        raise ValueError("Incluye al menos un insumo en la compra.")
    checked, seen = [], set()
    previous = previous or {}
    for r in rows:
        if not isinstance(r, dict):
            raise ValueError("Comprueba los datos de cada línea.")
        item = _item(db,r.get("item_id"))
        item_id = item["id"]
        if item_id in seen:
            raise ValueError("Agrupa la cantidad del mismo insumo en una sola línea.")
        seen.add(item_id)
        if r.get("piece_grams") not in (None,""):
            piece=inv.recipe_ingredient_quantity(item,{"grams":r["piece_grams"]})
            quantity=piece*_int(r.get("qty"),"número de piezas",1,1_000_000_000//piece)
            if weights is not None:
                weights[item_id]=piece
        else:
            quantity = inv.item_quantity(item["name"],r.get("qty"),unit=item["unit"],item=item,previous=previous.get(item_id))
        if "chicken_cuts" in r:
            parts=r["chicken_cuts"]
            if (not isinstance(parts,dict) or r.get("piece_grams") or
                not db.execute("SELECT 1 FROM inv_portion_groups WHERE base_id=?",(item_id,)).fetchone()):
                raise ValueError("Indica pecho y pierna en la línea de cuartos de pollo.")
            breast=inv._scaled(parts.get("pecho",0),1,"Cuartos de pecho",low=0)
            leg=inv._scaled(parts.get("pierna",0),1,"Cuartos de pierna",low=0)
            if (breast+leg)*1000!=quantity:
                raise ValueError("Los cuartos de pecho y pierna deben sumar la cantidad pedida.")
            if cuts is not None:
                cuts[item_id]=(breast,leg)
        cost = _int(r.get("unit_cents"), "precio unitario")
        _cap_line(quantity, cost)
        checked.append((item_id, quantity, cost))
    return checked


def _put_lines(db, purchase_id, lines, weights=None, cuts=None):
    db.executemany("INSERT INTO g_lines(purchase_id,item_id,qty_m,unit_cents) VALUES(?,?,?,?)",
                   ((purchase_id, *line) for line in lines))
    for item_id,piece in (weights or {}).items():
        db.execute("UPDATE g_lines SET piece_milli=? WHERE purchase_id=? AND item_id=?",(piece,purchase_id,item_id))
    for item_id,(breast,leg) in (cuts or {}).items():
        db.execute("UPDATE g_lines SET chicken_breast=?,chicken_leg=? WHERE purchase_id=? AND item_id=?",
                   (breast,leg,purchase_id,item_id))


def _assignee(db, value):
    if value in (None,"",0,"0"):
        return None
    delegate = _one(db,"SELECT id,role FROM users WHERE id=? AND active=1 AND deleted=0",
                    _int(value, "responsable", 1))
    if delegate["role"] not in PURCHASE_ROLES:
        raise ValueError("Elige una persona autorizada para compras.")
    return delegate["id"]

def _purchase_day(purchase):
    return purchase["purchase_day"] or purchase["created"][:10]


def _require_current_lot(day):
    if day!=inv.today():
        raise ValueError("El lote solo se puede modificar o enviar durante su día, hasta las 00:00 (Lima).")


def _purchase(db, user, p):
    _require(user, "admin")
    weights={}
    cuts={}
    lines = _lines(db,p.get("lines"),weights=weights,cuts=cuts)
    supplier = _text(p.get("supplier",""), "proveedor", 100, optional=True)
    _check_supplier_quotes(db,supplier,lines)
    delegate = _assignee(db,p.get("assignee_id"))
    created = stamp()
    origin = "Manual"
    if p.get("source_purchase_id"):
        source = _one(db,"SELECT * FROM g_purchases WHERE id=?",
                      _int(p["source_purchase_id"],"compra de origen",1))
        if source["status"] not in ("Enviada","Recibida"):
            raise ValueError("La hoja de origen debe estar cursada o recibida.")
        day = _purchase_day(source)
        origin = "Ampliación de " + inv.public("OC",source["id"])
    else:
        day = inv._date(p.get("purchase_day",created[:10]))
    _require_current_lot(day)
    cur = db.execute("""INSERT INTO g_purchases(origin,created,actor,supplier,assignee_id,status,purchase_day) OUTPUT INSERTED.id
                        VALUES(?,?,?,?,?,'Borrador',?)""",(origin,created,user["name"],supplier,delegate,day))
    _put_lines(db,cur.lastrowid,lines,weights,cuts)
    return cur.lastrowid


def _check_purchase_version(purchase, payload):
    if "version" in payload and _int(payload["version"],"versión",1) != purchase["version"]:
        raise ValueError("La hoja de compra cambió desde que la abriste. Cierra el formulario, actualiza y revisa la cotización.")


def _edit_purchase(db, user, p):
    _require(user, *PURCHASE_ROLES)
    purchase = _one(db,"SELECT * FROM g_purchases WHERE id=?",_int(p.get("id"), "compra", 1))
    if user["role"] != "admin" and purchase["assignee_id"] != user["id"]:
        raise PermissionError("Solo administración o el responsable delegado puede editar la compra.")
    sent=purchase["status"] in ("Enviada","Recibida")
    if not sent and purchase["status"]!="Borrador":
        raise ValueError("Abre la hoja aprobada como borrador para corregirla.")
    _require_current_lot(_purchase_day(purchase))
    _check_purchase_version(purchase,p)
    supplier = _text(p.get("supplier",purchase["supplier"]),"proveedor",100,optional=True)
    delegate = purchase["assignee_id"]
    if "assignee_id" in p and user["role"] == "admin":
        delegate = _assignee(db,p["assignee_id"])
    if sent:
        _edit_sent_purchase(db,user,purchase,p,supplier)
    elif "lines" in p:
        previous = dict(db.execute("SELECT item_id,qty_m FROM g_lines WHERE purchase_id=?",(purchase["id"],)))
        weights={}
        cuts={}
        lines = _lines(db,p["lines"],previous,weights,cuts)
        _check_supplier_quotes(db,supplier,lines)
        if user["role"] != "admin":
            # La delegación permite cotizar la hoja asignada, no consultar otros insumos.
            if any(item_id not in previous for item_id,_,_ in lines):
                raise PermissionError("La delegación solo permite editar los insumos de la hoja asignada.")
        db.execute("DELETE FROM g_lines WHERE purchase_id=?",(purchase["id"],))
        _put_lines(db,purchase["id"],lines,weights,cuts)
    elif supplier!=purchase["supplier"]:
        raise ValueError("Incluye los insumos y sus precios para cambiar de proveedor.")
    db.execute("UPDATE g_purchases SET supplier=?,assignee_id=?,version=version+1 WHERE id=?",(supplier,delegate,purchase["id"]))
    return purchase["id"]


def _edit_sent_purchase(db,user,purchase,p,supplier):
    pid=purchase["id"]
    existing={r["item_id"]:r for r in db.execute("SELECT * FROM g_lines WHERE purchase_id=?",(pid,))}
    previous={item_id:r["qty_m"] for item_id,r in existing.items()}
    weights={}
    existing_cuts={item_id:(dict(r).get("chicken_breast"),dict(r).get("chicken_leg")) for item_id,r in existing.items()}
    cuts={}
    lines=_lines(db,p["lines"],previous,weights,cuts) if "lines" in p else [
        (item_id,r["qty_m"],r["unit_cents"]) for item_id,r in existing.items()]
    if "lines" not in p:
        cuts=existing_cuts
    locked={item:r["unit_cents"] for item,r in existing.items()} if supplier==purchase["supplier"] else {}
    _check_supplier_quotes(db,supplier,lines,locked)
    if not supplier or any(not cost for _,_,cost in lines):
        raise ValueError("Indica el proveedor y cotiza todos los insumos de la lista enviada.")
    if user["role"]!="admin" and any(item_id not in existing for item_id,_,_ in lines):
        raise PermissionError("La delegación solo permite editar los insumos de la hoja asignada.")
    receipts=defaultdict(list)
    for receipt in db.execute("""SELECT r.*,i.decision FROM g_receipts r JOIN g_lines l ON l.id=r.line_id
          LEFT JOIN g_incidents i ON i.receipt_id=r.id WHERE l.purchase_id=? ORDER BY r.id""",(pid,)):
        receipts[receipt["item_id"]].append(receipt)
    proposed={item_id:(qty,cost) for item_id,qty,cost in lines}
    replacements = {row[0] for row in db.execute(
        """SELECT DISTINCT item_id FROM g_receipts WHERE replacement_purchase_id=?
           AND (replacement_waste_id IS NULL OR ISNULL(approved_m,-1)<>0)""",(pid,))}
    if replacements and (supplier!=purchase["supplier"] or not replacements.issubset(proposed)):
        raise ValueError("Conserva el proveedor y los insumos con reposiciones vinculadas a esta compra.")
    pending_lines=[]
    old_cost=new_cost=0
    for item_id in existing.keys()|proposed.keys():
        old=existing.get(item_id)
        qty,cost=proposed.get(item_id,(0,0))
        if qty and old and "lines" in p and weights.get(item_id)!=dict(old).get("piece_milli"):
            raise ValueError("Conserva el peso por pieza de la línea ya enviada.")
        reviewed=[r for r in receipts[item_id] if r["approved_m"] is not None]
        pending=[r for r in receipts[item_id] if r["approved_m"] is None]
        prior_cuts=existing_cuts.get(item_id,(None,None))
        next_cuts=cuts.get(item_id,(None,None))
        if reviewed and (prior_cuts!=next_cuts or prior_cuts[0] is not None and qty!=old["qty_m"]):
            raise ValueError("Los cortes de esta línea ya pasaron por Recepción. Agrega más cuartos en una ampliación del lote.")
        fixed=sum(r["approved_m"] if r["decision"]==0 else r["qty_m"] for r in reviewed)
        if reviewed and (not qty or qty<fixed or cost!=old["unit_cents"] or supplier!=purchase["supplier"]):
            raise ValueError("Conserva los insumos ya revisados, su cantidad tramitada, su costo y su proveedor.")
        remaining=qty-fixed
        committed=sum(_amount(r["qty_m"],r["unit_cents"]) for r in pending)
        old_cost+=committed
        new_cost+=committed if old and (qty,cost)==(old["qty_m"],old["unit_cents"]) else _amount(remaining,cost)
        pending_lines.append((item_id,old,qty,cost,remaining,pending))
    if new_cost>old_cost and new_cost-old_cost>budget(db)["available_cents"]:
        raise ValueError("Saldo insuficiente para aumentar el importe pendiente de recepción.")
    at=stamp()
    for item_id,old,qty,cost,remaining,pending in pending_lines:
        if old and qty and existing_cuts[item_id]!=cuts.get(item_id,(None,None)):
            db.execute("UPDATE g_lines SET chicken_breast=?,chicken_leg=? WHERE id=?",
                       (*cuts.get(item_id,(None,None)),old["id"]))
            db.execute("UPDATE g_receipts SET version=version+1 WHERE line_id=? AND approved_m IS NULL",(old["id"],))
        if old and (qty,cost)==(old["qty_m"],old["unit_cents"]) and supplier==purchase["supplier"]:
            continue
        for r in pending:
            db.execute("DELETE FROM g_receipts WHERE id=?",(r["id"],))
        if not qty:
            db.execute("DELETE FROM g_lines WHERE id=?",(old["id"],))
            continue
        if old:
            line_id=old["id"]
            db.execute("UPDATE g_lines SET qty_m=?,unit_cents=? WHERE id=?",(qty,cost,line_id))
        else:
            line_id=db.execute("""INSERT INTO g_lines(purchase_id,item_id,qty_m,unit_cents) OUTPUT INSERTED.id
                                  VALUES(?,?,?,?)""",(pid,item_id,qty,cost)).lastrowid
            if item_id in weights:
                db.execute("UPDATE g_lines SET piece_milli=? WHERE id=?",(weights[item_id],line_id))
            if item_id in cuts:
                db.execute("UPDATE g_lines SET chicken_breast=?,chicken_leg=? WHERE id=?",(*cuts[item_id],line_id))
        if remaining:
            db.execute("""INSERT INTO g_receipts(item_id,line_id,supplier,qty_m,unit_cents,created,actor)
                          VALUES(?,?,?,?,?,?,?)""",(item_id,line_id,supplier,remaining,cost,at,user["name"]))
            piece=dict(old).get("piece_milli") if old else weights.get(item_id)
            if piece:
                db.execute("UPDATE g_receipts SET piece_milli=? WHERE line_id=? AND approved_m IS NULL",(piece,line_id))
    _sync_purchase_receipt_state(db,pid)
    _sync_purchase_expense(db,pid,user["name"])


def _decide(db, user, p):
    _require(user,"admin")
    purchase = _one(db,"SELECT * FROM g_purchases WHERE id=?",_int(p.get("id"),"compra",1))
    if purchase["status"] != "Borrador":
        raise ValueError("La compra ya fue evaluada.")
    _require_current_lot(_purchase_day(purchase))
    _check_purchase_version(purchase,p)
    approve = _flag(p)
    if approve:
        _check_purchase_funds(db,_quoted_purchase(db,purchase))
    db.execute("UPDATE g_purchases SET status=?,reviewed_at=?,reviewer=?,version=version+1 WHERE id=?",
               ("Aprobada" if approve else "Rechazada",stamp(),user["name"],purchase["id"]))
    return purchase["id"]


def _reopen_purchase(db, user, p):
    _require(user,"admin")
    purchase = _one(db,"SELECT * FROM g_purchases WHERE id=?",_int(p.get("id"),"compra",1))
    if purchase["status"] != "Aprobada":
        raise ValueError("Solo se puede revisar una compra aprobada que todavía no se ha cursado.")
    _require_current_lot(_purchase_day(purchase))
    _check_purchase_version(purchase,p)
    db.execute("""UPDATE g_purchases SET status='Borrador',version=version+1,
                  reviewed_at=NULL,reviewer=NULL WHERE id=?""",(purchase["id"],))
    return purchase["id"]


def _dispatch(db, user, p):
    _require(user,"admin")
    purchase = _one(db,"SELECT * FROM g_purchases WHERE id=?",_int(p.get("id"),"compra",1))
    if purchase["status"] != "Aprobada":
        raise ValueError("Solo se puede cursar una compra aprobada y pendiente de envío.")
    _check_purchase_version(purchase,p)
    _require_current_lot(_purchase_day(purchase))
    _dispatch_purchase(db,user,purchase)
    return purchase["id"]


def _quoted_purchase(db,purchase):
    lines = list(db.execute("SELECT * FROM g_lines WHERE purchase_id=?",(purchase["id"],)))
    if not purchase["supplier"] or not lines or any(not r["unit_cents"] for r in lines):
        raise ValueError(f"Completa el proveedor y la cotización en {inv.public('OC',purchase['id'])}.")
    _check_supplier_quotes(db,purchase["supplier"],[(r["item_id"],r["qty_m"],r["unit_cents"]) for r in lines])
    return lines


def _check_purchase_funds(db,lines):
    cost = sum(_amount(r["qty_m"],r["unit_cents"]) for r in lines)
    if cost > budget(db)["available_cents"]:
        raise ValueError("Saldo insuficiente para esta compra. Revisa el presupuesto disponible.")


def _dispatch_purchase(db,user,purchase,*,planned_lines=None):
    lines=_quoted_purchase(db,purchase) if planned_lines is None else planned_lines
    _check_purchase_funds(db,lines)
    at = stamp()
    db.executemany("""INSERT INTO g_receipts(item_id,line_id,supplier,qty_m,unit_cents,created,actor)
                      VALUES(?,?,?,?,?,?,?)""",
                   ((r["item_id"],r["id"],purchase["supplier"],r["qty_m"],r["unit_cents"],at,user["name"]) for r in lines))
    for line in lines:
        piece=dict(line).get("piece_milli")
        if piece:
            db.execute("UPDATE g_receipts SET piece_milli=? WHERE line_id=? AND approved_m IS NULL",(piece,line["id"]))
    items = {r["item_id"] for r in lines}
    for claim in _pending_replacements(db):
        if claim["item_id"] in items and claim["supplier"].strip().lower()==purchase["supplier"].strip().lower():
            db.execute("""INSERT INTO g_receipts(item_id,supplier,qty_m,unit_cents,created,actor,
                             replacement_for,replacement_purchase_id,replacement_waste_id) VALUES(?,?,?,0,?,?,?,?,?)""",
                       (claim["item_id"],purchase["supplier"],claim["remaining_m"],at,user["name"],claim.get("id"),purchase["id"],claim.get("waste_id")))
            if claim.get("piece_milli"):
                field="replacement_waste_id" if claim.get("waste_id") else "replacement_for"
                db.execute(f"UPDATE g_receipts SET piece_milli=? WHERE {field}=? AND replacement_purchase_id=? AND approved_m IS NULL",
                           (claim["piece_milli"],claim.get("waste_id") or claim["id"],purchase["id"]))
    db.execute("""UPDATE g_purchases SET status='Enviada',sent_at=?,sender=?,version=version+1,
                  reviewed_at=COALESCE(reviewed_at,?),reviewer=COALESCE(reviewer,?) WHERE id=?""",
               (at,user["name"],at,user["name"],purchase["id"]))
    _sync_purchase_expense(db,purchase["id"],user["name"],day=inv.business_day(db))


def _send_purchase_list(db,user,p):
    _require(user,"admin")
    day=inv._date(p.get("day"))
    _require_current_lot(day)
    expected=p.get("orders")
    if not isinstance(expected,list) or not expected or any(not isinstance(r,dict) for r in expected):
        raise ValueError("Selecciona un lote con hojas de compra pendientes de envío.")
    versions={_int(r.get("id"),"compra",1):_int(r.get("version"),"versión",1) for r in expected}
    purchases=list(db.execute("""SELECT * FROM g_purchases
                WHERE COALESCE(purchase_day,LEFT(created,10))=? AND status IN ('Borrador','Aprobada') ORDER BY id""",(day,)))
    if versions!={r["id"]:r["version"] for r in purchases}:
        raise ValueError("La lista del día cambió. Actualiza antes de enviarla.")
    for purchase in purchases:
        _dispatch_purchase(db,user,purchase)
    return {"day":day,"sent":len(purchases)}


def _configure(db, user, p, *, funds):
    _require(user,"admin")
    if funds:
        opening = _int(p.get("opening_cents"),"fondo inicial")
        db.execute("UPDATE g_settings SET opening_cents=? WHERE id=1",(opening,))
    else:
        time = p.get("time")
        if not isinstance(time,str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",time):
            raise ValueError("Introduce la hora en el formato de 24 horas HH:MM.")
        db.execute("UPDATE g_settings SET run_time=? WHERE id=1",(time,))
    return 1


def _report(db, actor, scheduled, stocks=None, at=None):
    created = at or stamp()
    day = created[:10]
    if scheduled:
        previous = db.execute("SELECT id FROM g_reports WHERE day=? AND scheduled=1",(day,)).fetchone()
        if previous:
            return previous[0]
    stocks = inv.stock(db) if stocks is None else stocks
    shortages, lines = [], []
    for item in stocks:
        minimum = round(item["min_qty"]*1000)
        available = round(item["available"]*1000)
        if available > minimum:
            continue
        # Restablecer un objetivo de dos mínimos; en un mínimo cero proponemos una unidad.
        suggested = max(1000 if minimum == 0 else 1, minimum*2-available)
        _, size = inv.quantity_measure(item)
        potato_step = inv.potato_quantity_step(item["name"],item["unit"])
        if potato_step:
            size = lcm(size or 1,potato_step)
        if not size and not inv.allows_decimal(item["name"]) and item["unit"].strip().casefold() not in inv.SMALL_STOCK_UNITS:
            size = 1000
        if size:
            suggested = ((suggested+size-1)//size)*size
        shortages.append((item["id"],available,minimum,suggested))
        lines.append((item["id"],suggested,_price(db,item["id"])))
    purchase_id = None
    if lines:
        purchase_id = db.execute("""INSERT INTO g_purchases(origin,created,actor,supplier,status,purchase_day) OUTPUT INSERTED.id
                                    VALUES('Faltantes',?,?,'','Borrador',?)""",(created,actor,day)).lastrowid
        _put_lines(db,purchase_id,lines)
    report_id = db.execute("INSERT INTO g_reports(day,created,scheduled,purchase_id) OUTPUT INSERTED.id VALUES(?,?,?,?)",
                           (day,created,int(scheduled),purchase_id)).lastrowid
    if purchase_id:
        db.execute("UPDATE g_purchases SET shortage_report_id=? WHERE id=?",(report_id,purchase_id))
    db.executemany("INSERT INTO g_shortage VALUES(?,?,?,?,?)",((report_id,*s) for s in shortages))
    return report_id


def _fair_shortage_quantities(lines,available):
    """Raise coverage proportionally, then redistribute money left by indivisible units."""
    limits=[line["needed_m"]//line["step_m"] for line in lines]
    steps=[line["step_m"] for line in lines]
    prices=[line["unit_cents"] for line in lines]
    counts=[0]*len(lines)
    active=[i for i,n in enumerate(limits) if n]
    precision=10**12

    def cost(i,count):
        return _amount(steps[i]*count,prices[i])

    while active and available>0:
        low,high=0,precision
        while low<high:
            mid=(low+high+1)//2
            extra=sum(cost(i,max(counts[i],limits[i]*mid//precision))-cost(i,counts[i]) for i in active)
            if extra<=available:
                low=mid
            else:
                high=mid-1
        for i in active:
            target=max(counts[i],limits[i]*low//precision)
            available-=cost(i,target)-cost(i,counts[i])
            counts[i]=target
        next_active=[]
        for i in sorted(active,key=lambda i:(Fraction(counts[i],limits[i]),cost(i,counts[i]+1)-cost(i,counts[i]))):
            if counts[i]>=limits[i]:
                continue
            extra=cost(i,counts[i]+1)-cost(i,counts[i])
            if extra<=available:
                counts[i]+=1
                available-=extra
                if counts[i]<limits[i]:
                    next_active.append(i)
        active=next_active
    return [count*step for count,step in zip(counts,steps)]


def _shortage_quotes(db):
    quotes={}
    for row in db.execute("""SELECT c.supplier,c.areas,p.item_id,p.unit_cents,i.area
        FROM g_supplier_prices p JOIN g_supplier_contacts c ON c.catalog_id=p.catalog_id
        JOIN inv_items i ON i.id=p.item_id WHERE p.unit_cents IS NOT NULL ORDER BY p.unit_cents,c.supplier"""):
        if row["area"] in json.loads(row["areas"]):
            quotes.setdefault(row["item_id"],(row["supplier"],row["unit_cents"],"Catálogo"))
    for row in db.execute("""SELECT r.item_id,r.supplier,r.unit_cents FROM g_receipts r
        WHERE r.approved_m>0 AND r.unit_cents>0 AND NULLIF(LTRIM(RTRIM(r.supplier)),N'') IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM g_supplier_contacts c WHERE LOWER(c.supplier)=LOWER(r.supplier)
                        AND c.account_email IS NOT NULL)
        ORDER BY r.reviewed_at DESC,r.id DESC"""):
        quotes.setdefault(row["item_id"],(row["supplier"],row["unit_cents"],"Última recepción"))
    return quotes


def _shortage_plan(db,user,p):
    _require(user,"admin")
    report=_one(db,"SELECT * FROM g_reports WHERE id=?",_int(p.get("id"),"informe",1))
    linked=list(db.execute("SELECT * FROM g_purchases WHERE shortage_report_id=? ORDER BY id",(report["id"],)))
    if any(row["sent_at"] is not None for row in linked):
        raise ValueError("Este informe ya tiene una lista enviada a Recepción.")
    draft=next((row for row in linked if row["status"]=="Borrador" and row["version"]==1 and not row["supplier"]),None)
    if any(row["status"] in ("Borrador","Aprobada") and (not draft or row["id"]!=draft["id"]) for row in linked):
        raise ValueError("El informe tiene una hoja editada. Revisa y envía esa hoja desde Compras.")
    quotes=_shortage_quotes(db)
    stock={row["id"]:row for row in inv.stock(db)}
    incoming=defaultdict(int)
    for item_id,qty in db.execute("SELECT item_id,SUM(qty_m) FROM g_receipts WHERE approved_m IS NULL AND (line_id IS NOT NULL OR replacement_purchase_id IS NOT NULL) GROUP BY item_id"):
        incoming[item_id]=qty
    entries=[]
    for row in db.execute("SELECT item_id,available_m,suggested_m FROM g_shortage WHERE report_id=? ORDER BY item_id",(report["id"],)):
        item=stock[row["item_id"]]
        suggestion=row["suggested_m"]
        need=min(suggestion,max(0,row["available_m"]+suggestion-round(item["available"]*1000)-incoming[item["id"]]))
        factor=inv.recipe_grams_per_milli(item["unit"])
        potato=inv.potato_quantity_step(item["name"],item["unit"])
        piece=int(item["default_piece_grams"]/factor) if item["default_piece_grams"] and factor and not potato else None
        _,size=inv.quantity_measure(item)
        step=piece or (lcm(size or 1,potato) if potato else size)
        if not step:
            step=1 if inv.allows_decimal(item["name"]) or item["unit"].strip().casefold() in inv.SMALL_STOCK_UNITS else 1000
        supplier,price,source=quotes.get(item["id"],("",0,""))
        entries.append(dict(item_id=item["id"],item_name=item["name"],unit=item["unit"],
            display_unit=(item["display_unit"] or "piezas") if piece else item["display_unit"],display_unit_milli=piece or item["display_unit_milli"],
            suggested_m=suggestion,needed_m=need,step_m=step,piece_milli=piece,
            supplier=supplier,unit_cents=price,source=source,qty_m=0,total_cents=0))
    balance=max(0,budget(db)["available_cents"])
    eligible=[line for line in entries if line["needed_m"] and line["supplier"]]
    for line,qty in zip(eligible,_fair_shortage_quantities(eligible,balance)):
        line.update(qty_m=qty,total_cents=_amount(qty,line["unit_cents"]))
    day=inv.today()
    total=sum(line["total_cents"] for line in entries)
    planned=dict(day=day,lines=entries,total_cents=total,available_cents=balance,draft_id=draft["id"] if draft else None)
    planned["signature"]=hashlib.sha256(json.dumps(planned,sort_keys=True).encode()).hexdigest()
    return planned


def _send_shortage_purchase(db,user,p):
    plan=_shortage_plan(db,user,p)
    if plan["signature"]!=p.get("signature"):
        raise ValueError("La disponibilidad, los precios o el saldo cambiaron. Vuelve a abrir la propuesta.")
    groups=defaultdict(list)
    for line in plan["lines"]:
        if line["qty_m"]:
            groups[line["supplier"]].append(line)
    if not groups:
        raise ValueError("El informe no tiene cantidades que se puedan enviar con el saldo y las cotizaciones disponibles.")
    report_id=_int(p.get("id"),"informe",1)
    now=stamp()
    day=plan["day"]
    _require_current_lot(day)
    purchases=[]
    for supplier,lines in groups.items():
        draft_id=plan["draft_id"] if not purchases else None
        if draft_id:
            db.execute("UPDATE g_purchases SET supplier=?,purchase_day=?,created=?,actor=? WHERE id=?",
                       (supplier,day,now,user["name"],draft_id))
            db.execute("DELETE FROM g_lines WHERE purchase_id=?",(draft_id,))
            purchase_id=draft_id
        else:
            purchase_id=db.execute("""INSERT INTO g_purchases(origin,created,actor,supplier,status,purchase_day,shortage_report_id)
                OUTPUT INSERTED.id VALUES(N'Faltantes',?,?,?,N'Borrador',?,?)""",(now,user["name"],supplier,day,report_id)).lastrowid
        _put_lines(db,purchase_id,[(line["item_id"],line["qty_m"],line["unit_cents"]) for line in lines],
                   {line["item_id"]:line["piece_milli"] for line in lines if line["piece_milli"]})
        purchase=_one(db,"SELECT * FROM g_purchases WHERE id=?",purchase_id)
        saved_lines=list(db.execute("SELECT * FROM g_lines WHERE purchase_id=?",(purchase_id,)))
        _dispatch_purchase(db,user,purchase,planned_lines=saved_lines)
        purchases.append(purchase_id)
    db.execute("UPDATE g_reports SET purchase_id=? WHERE id=?",(purchases[0],report_id))
    return dict(day=day,sent=len(purchases),total_cents=plan["total_cents"])


def _configure_alerts(db, user, payload):
    _require(user, "admin")
    item = inv._item(db, payload.get("item_id"))
    minimum = inv.item_quantity(item["name"],payload.get("min_qty"),"Cantidad mínima crítica",unit=item["unit"],item=item,
                                minimum=0,previous=item["min_qty"])

    if "warn_days" in payload:
        source_id, _ = inv.porciones.resolve(db, item["id"], 0)
        source = item if source_id == item["id"] else inv._item(db, source_id)
        if not source["perishable"]:
            raise ValueError("Selecciona un insumo que requiera vencimiento para configurar el aviso.")
        days = inv._scaled(payload["warn_days"], 1, "Días de aviso", 0, 3650)
        db.execute("""UPDATE inv_items SET warn_days=? WHERE id=? OR id IN
                      (SELECT item_id FROM inv_stock_equivalents WHERE base_id=?)""",
                   (days, source_id, source_id))

    db.execute("UPDATE inv_items SET min_qty=? WHERE id=?", (minimum, item["id"]))
    return item["id"]


def _alerts(db, stocks):
    now = date.fromisoformat(inv.today())
    by_id = {i["id"]:i for i in stocks}
    active = {}
    for i in stocks:
        if i["available"] <= i["min_qty"]:
            unit,size=inv.quantity_measure(i)
            if not unit and not inv.allows_decimal(i["name"]):
                unit=inv.SMALL_STOCK_UNITS.get(i["unit"].strip().casefold())
                size=1
            available=str(round(i["available"]*1000)//size) if unit else f"{i['available']:g}"
            active[f"min.{i['id']}"] = ("Stock mínimo",i["id"],
                f"{i['name']} alcanzó el mínimo. Disponible al activar la alerta: {available} {unit or i['unit']}.")
    for lot in inv.batches(db):
        if lot["physical"] <= 0 or not lot["expiry"]:
            continue
        i = by_id[lot["item_id"]]
        days = (date.fromisoformat(lot["expiry"]) - now).days
        if i["perishable"] and 0 <= days <= i["warn_days"]:
            active[f"vence.{lot['id']}"] = ("Próximo a vencer", i["id"],
                f"{i['name']}: el lote LT{lot['id']:04d} vence el {lot['expiry']}.")
    existing = {r["event_key"]:r["id"] for r in db.execute("SELECT id,event_key FROM g_alerts WHERE closed IS NULL")}
    at = stamp()
    db.executemany("UPDATE g_alerts SET closed=? WHERE id=?",
                   ((at,existing[k]) for k in existing.keys()-active.keys()))
    db.executemany("INSERT INTO g_alerts(event_key,kind,item_id,message,created) VALUES(?,?,?,?,?)",
                   ((k,*active[k],at) for k in active.keys()-existing.keys()))


def tick(db):
    inv.expire(db)
    stocks = inv.stock(db)
    _alerts(db,stocks)
    run_time = _one(db,"SELECT run_time FROM g_settings WHERE id=1")[0]
    at = stamp()
    if at[11:16] >= run_time:
        _report(db,"Sistema",True,stocks,at)


def _next_cash_expense_number(db,day):
    return db.execute("SELECT COALESCE(MAX(receipt_no),0)+1 FROM cash_expenses WHERE day=?",(day,)).fetchone()[0]


def _insert_cash_expense(db,day,kind,reference,concept,amount,actor,*,purchase_id=None):
    number=_next_cash_expense_number(db,day)
    receipt=db.execute("""INSERT INTO cash_expenses(day,receipt_no,kind,reference,concept,cents,actor,purchase_id)
                         OUTPUT INSERTED.id VALUES(?,?,?,?,?,?,?,?)""",
                       (day,number,kind,reference,concept,amount,actor,purchase_id)).lastrowid
    return {"id":receipt,"code":inv.public("BL",number)}


def _sync_purchase_expense(db,purchase_id,actor,*,day=None,reconcile=False):
    linked=db.execute("SELECT id,cents,void_at FROM cash_expenses WHERE purchase_id=?",(purchase_id,)).fetchone()
    receipts=db.execute("""SELECT r.qty_m,r.approved_m,r.unit_cents,r.line_id,
                           CASE WHEN i.id IS NOT NULL AND i.closed IS NULL THEN 1 ELSE 0 END AS pending_issue
                           FROM g_receipts r JOIN g_lines l ON l.id=r.line_id
                           LEFT JOIN g_incidents i ON i.receipt_id=r.id WHERE l.purchase_id=?""",(purchase_id,))
    amount=sum(sum(_receipt_cost(r)) for r in receipts)
    if linked:
        if not amount and not linked["void_at"]:
            db.execute("""UPDATE cash_expenses SET void_at=?,void_reason=?,void_by=? WHERE id=?""",
                       (inv.now(),"Compra sin importe recibido ni pendiente",actor,linked["id"]))
        elif amount and (linked["cents"]!=amount or linked["void_at"]):
            db.execute("""UPDATE cash_expenses SET cents=?,void_at=NULL,void_reason=NULL,void_by=NULL WHERE id=?""",
                       (amount,linked["id"]))
    elif amount:
        if day is None:
            purchase=_one(db,"SELECT sent_at FROM g_purchases WHERE id=?",purchase_id)
            day=purchase["sent_at"][:10]
        code=inv.public("OC",purchase_id)
        if reconcile:
            manual=db.execute("""UPDATE cash_expenses SET purchase_id=?
                                 WHERE purchase_id IS NULL AND day=? AND kind='Mercado'
                                   AND reference=? AND cents=? AND void_at IS NULL""",
                              (purchase_id,day,code,amount))
            if manual.rowcount:
                return
        _insert_cash_expense(db,day,"Mercado","","Compra enviada · "+code,amount,actor,purchase_id=purchase_id)


def register_existing_purchase_expenses(db):
    for r in db.execute("""SELECT id,sent_at,COALESCE(sender,actor) AS actor FROM g_purchases
                           WHERE sent_at IS NOT NULL AND status IN ('Enviada','Recibida') ORDER BY sent_at,id"""):
        _sync_purchase_expense(db,r["id"],r["actor"],day=r["sent_at"][:10],reconcile=True)


def _record_cash_expense(db,user,payload,day):
    kind=payload.get("kind")
    if kind not in ("Personal","Mercado"):
        raise ValueError("Tipo de gasto inválido.")
    reference=_text(payload.get("reference",""),"referencia externa",100,optional=True)
    if reference and db.execute("SELECT id FROM cash_expenses WHERE day=? AND kind=? AND reference=? AND void_at IS NULL",
                                (day,kind,reference)).fetchone():
        raise ValueError("La referencia ya está registrada para esta jornada.")
    concept=inv._text(payload.get("concept"),"concepto",300)
    amount=inv._scaled(payload.get("amount"),100,"Importe")
    return _insert_cash_expense(db,day,kind,reference,concept,amount,user["name"])


def act(db, user, action, payload):
    if action=="gestion.preview_shortage_purchase":
        return _shortage_plan(db,user,payload)
    if action=="gestion.send_shortage_purchase":
        return _send_shortage_purchase(db,user,payload)
    if action=="gestion.send_purchase_list":
        return _send_purchase_list(db,user,payload)
    handlers = {
        "gestion.configure_alerts":_configure_alerts,
        "gestion.receipt":_receipt, "gestion.receive":_receive, "gestion.resolve":_resolve,
        "gestion.supplier_resolution":_supplier_resolution,
        "gestion.supplier_whatsapp":_save_supplier_whatsapp, "gestion.supplier_save":_save_supplier,
        "gestion.supplier_price":_supplier_price,"gestion.register_supplier_items":_register_supplier_items,
        "gestion.waste_cost":_set_waste_cost,
        "gestion.waste":_waste, "gestion.review_waste":_review_waste,
        "gestion.answer_waste_supplier":_answer_waste_supplier,"gestion.undo_waste":_undo_waste,
        "gestion.purchase":_purchase, "gestion.edit_purchase":_edit_purchase,
        "gestion.decide":_decide, "gestion.reopen":_reopen_purchase, "gestion.dispatch":_dispatch,
    }
    if action in handlers:
        result = handlers[action](db,user,payload)
    elif action=="gestion.cash_day":
        inv._role(user,"admin","caja")
        day=date.fromisoformat(payload["day"]).isoformat() if payload.get("day") else None
        previous=inv.business_day(db)
        if payload.get("expected_day",previous)!=previous:
            raise ValueError("La jornada cambió en otro equipo. Actualiza antes de abrir otra fecha.")
        active=day or inv.today()
        if previous!=active:
            db.execute("IF NOT EXISTS(SELECT 1 FROM cash_days WHERE day=?) INSERT cash_days(day) VALUES(?)",(previous,previous))
        db.execute("""IF NOT EXISTS(SELECT 1 FROM cash_days WHERE day=?)
                      INSERT cash_days(day,opened_at,opened_by) VALUES(?,?,?)""",(active,active,inv.now(),user["name"]))
        db.execute("UPDATE g_settings SET work_day=? WHERE id=1",(day,))
        return {"day":active}
    elif action in {"gestion.cash_expense","gestion.void_expense"}:
        inv._role(user,"admin","caja")
        day=inv.business_day(db)
        if payload.get("day")!=day:
            raise ValueError("La jornada cambió. Actualiza Caja antes de continuar.")
        if action=="gestion.void_expense":
            reason=inv._text(payload.get("reason"),"motivo",300)
            if not db.execute("""UPDATE cash_expenses SET void_reason=?,void_by=?,void_at=?
                                  WHERE id=? AND day=? AND void_at IS NULL AND purchase_id IS NULL""",
                              (reason,user["name"],inv.now(),inv._id(payload.get("id")),day)).rowcount:
                raise ValueError("El gasto no se puede anular aquí. Los gastos de compra se ajustan en Compras y Recepción.")
            return {}
        return _record_cash_expense(db,user,payload,day)
    elif action in {"gestion.fund","gestion.schedule"}:
        result = _configure(db,user,payload,funds=action=="gestion.fund")
    elif action == "gestion.report":
        _require(user,"admin")
        result = _report(db,user["name"],False)
    else:
        raise ValueError("Operación de gestión desconocida.")
    prefixes = {"receipt":"RC","receive":"RC","resolve":"INC","waste":"ME",
                "review_waste":"ME","purchase":"OC","edit_purchase":"OC","decide":"OC",
                "reopen":"OC","dispatch":"OC","report":"INF"}
    prefix = prefixes.get(action.split(".")[-1])
    return {"id":result, "code":f"{prefix}{result:04d}"} if prefix else {"id":result}


def _with_code(row, prefix):
    return dict(row, code=f"{prefix}{row['id']:04d}")


def _receipt_loss_events(row):
    expected, approved = row["qty_m"], row["approved_m"]
    rejected = _rejected_qty(row)
    if rejected <= 0:
        return []
    cost = _amount(rejected, row["unit_cents"])
    committed = 0
    if row["purchase_expense_day"] and not row["closed"]:
        pending = expected - approved
        committed = _amount(pending, row["unit_cents"]) - _amount(pending - rejected, row["unit_cents"])
    loss = dict(id=row["id"], code=inv.public("RC", row["receipt_id"]), item_name=row["item_name"],
                supplier=row["supplier"], reason=row["reason"], reviewer=row["actor"],
                day=row["loss_day"] or row["created"][:10], cost_cents=cost, reversal=False,
                purchase_expense_day=row["purchase_expense_day"], committed_cents=min(cost, committed))
    if row["decision"] == 0:
        reversal = dict(loss, day=row["reversal_day"] or row["closed"][:10], cost_cents=-cost,
                        reason=row["resolution"], reviewer=row["closer"], reversal=True)
        return [loss, reversal]
    refund = dict(row).get("refund_cents")
    if refund:
        return [loss,dict(loss,day=row["refund_day"],cost_cents=-refund,
                 reviewer=row["refund_actor"],reason=row["refund_reference"] or "Reembolso del proveedor",
                 reversal=True,refund=True,committed_cents=0,purchase_expense_day=None)]
    return [loss]


def state(db, user):
    admin = user["role"] == "admin"
    receiving = user["role"] in {"admin","recepcion","caja"}
    result = {"receipts":[], "wastes":[], "incidents":[], "alerts":[], "purchases":[],
              "reports":[], "budget":None, "schedule":None}
    if user["role"] in PURCHASE_ROLES:
        result["suppliers"] = [dict(row,areas=json.loads(row["areas"])) for row in db.execute(
            "SELECT supplier,whatsapp,areas,account_email FROM g_supplier_contacts ORDER BY supplier")]
        for contact in result["suppliers"]:
            contact["prices"]=_supplier_quotes(db,contact["supplier"])
    if user["role"] in ("admin","caja"):
        active_day=inv.business_day(db)
        result["registered_days"]=[dict(r) for r in db.execute("""WITH days(day) AS (
            SELECT day FROM cash_days UNION SELECT day FROM inv_orders UNION SELECT day FROM cash_expenses
            UNION SELECT COALESCE(expense_day,LEFT(reviewed_at,10)) FROM g_wastes WHERE status=N'Aprobada'
            UNION SELECT COALESCE(loss_day,LEFT(created,10)) FROM g_incidents
            UNION SELECT COALESCE(reversal_day,LEFT(closed,10)) FROM g_incidents WHERE decision=0
            UNION SELECT refund_day FROM g_incidents
            UNION SELECT replacement_day FROM g_receipts
            UNION SELECT COALESCE(s.cash_day,LEFT(o.paid_at,10)) FROM inv_sales s JOIN inv_orders o ON o.id=s.order_id
            UNION SELECT COALESCE(cash_day,LEFT(at,10)) FROM inv_returns UNION SELECT cash_day FROM sale_voids UNION SELECT cash_day FROM refund_reversals UNION SELECT CAST(? AS nvarchar(10)))
            SELECT days.day,d.opened_at,d.opened_by FROM days LEFT JOIN cash_days d ON days.day=d.day
            WHERE days.day IS NOT NULL ORDER BY days.day DESC""",(active_day,))]
        result["cash_expenses"]=[dict(r,code=inv.public("BL",r["receipt_no"])) for r in
                                 db.execute("SELECT * FROM cash_expenses ORDER BY day DESC,receipt_no DESC")]
        result["waste_expenses"]=[_with_code(r,"ME") for r in db.execute("""
            SELECT w.id,w.lot_id,w.cost_cents,w.reason,w.reviewer,i.name AS item_name,
                   COALESCE(w.expense_day,LEFT(w.reviewed_at,10)) AS day
            FROM g_wastes w JOIN inv_items i ON i.id=w.item_id
            WHERE w.status=N'Aprobada' AND w.supplier_recognized=0 ORDER BY day DESC,w.id DESC""")]
        result["next_cash_expense_code"]=inv.public("BL",_next_cash_expense_number(db,active_day))
        result["receipt_losses"]=[]
    if receiving:
        for r in db.execute("""SELECT r.id,r.item_id,i.code item_code,i.name item_name,i.unit,i.display_unit,i.display_unit_milli,i.area,i.perishable,r.supplier,r.qty_m,
                r.approved_m,r.received_m,r.reason,r.created,r.actor,r.reviewed_at,r.reviewer,r.unit_cents,r.version,
                r.lot_id,l.expiry,r.piece_milli,COALESCE(k.purchase_id,r.replacement_purchase_id) purchase_id,
                COALESCE(p.purchase_day,LEFT(p.created,10)) purchase_day,r.replacement_for,r.replacement_waste_id,r.supplier_lot,
                k.chicken_breast,k.chicken_leg
                FROM g_receipts r JOIN inv_items i ON i.id=r.item_id
                LEFT JOIN g_lines k ON k.id=r.line_id LEFT JOIN inv_lots l ON l.id=r.lot_id
                LEFT JOIN g_purchases p ON p.id=COALESCE(k.purchase_id,r.replacement_purchase_id)
                ORDER BY CASE WHEN r.approved_m IS NULL THEN 0 ELSE 1 END,r.id DESC"""):
            receipt = _with_code(r, "RC")
            if receipt.get("piece_milli"):
                receipt.update(display_unit=receipt["display_unit"] or "piezas",display_unit_milli=receipt["piece_milli"])
            expected, accepted = receipt.pop("qty_m"),receipt.pop("approved_m")
            received = receipt.pop("received_m")
            receipt["qty"] = inv.num(expected)
            receipt["approved"] = None if accepted is None else inv.num(accepted)
            receipt["received"] = None if received is None else inv.num(received)
            receipt["status"] = ("Pendiente" if accepted is None else "No entregada" if received == 0 else "Rechazada" if accepted == 0
                                 else "Aprobada" if accepted == expected and received in (None,expected) else "Parcial")
            if not admin:
                receipt.pop("unit_cents")
            result["receipts"].append(receipt)
        recovered=defaultdict(list)
        for row in db.execute("""SELECT replacement_for,approved_m,replacement_day,reviewer FROM g_receipts
                                  WHERE replacement_for IS NOT NULL AND approved_m>0 ORDER BY id"""):
            recovered[row["replacement_for"]].append(row)
        for r in db.execute("""SELECT p.id,p.receipt_id,r.item_id,k.purchase_id,COALESCE(c.purchase_day,LEFT(c.created,10)) purchase_day,
                i.code AS item_code,i.area,i.name item_name,i.unit,i.display_unit,i.display_unit_milli,r.supplier,contact.whatsapp,
                r.supplier_lot,r.lot_id,lot.expiry,
                r.qty_m,r.received_m,r.approved_m,r.reason,p.created,r.reviewer AS actor,r.unit_cents,p.loss_day,p.reversal_day,
                p.resolution,p.closed,p.closer,p.decision,p.supplier_outcome,p.refund_cents,p.refund_day,p.refund_actor,p.refund_reference,
                expense.day AS purchase_expense_day
                FROM g_incidents p JOIN g_receipts r ON r.id=p.receipt_id
                JOIN inv_items i ON i.id=r.item_id LEFT JOIN g_lines k ON k.id=r.line_id
                LEFT JOIN g_purchases c ON c.id=k.purchase_id
                LEFT JOIN inv_lots lot ON lot.id=r.lot_id
                LEFT JOIN cash_expenses expense ON expense.purchase_id=k.purchase_id AND expense.void_at IS NULL
                LEFT JOIN g_supplier_contacts contact ON LOWER(contact.supplier)=LOWER(LTRIM(RTRIM(r.supplier)))
                ORDER BY CASE WHEN p.closed IS NULL THEN 0 ELSE 1 END,p.id DESC"""):
            issue = _with_code(r,"INC")
            paid = _rejected_qty(r)
            issue["rejected_cost_cents"] = _amount(paid,r["unit_cents"]) if user["role"] in PURCHASE_ROLES else None
            issue["recovered"] = inv.num(sum(x["approved_m"] for x in recovered[r["id"]]))
            if user["role"] in PURCHASE_ROLES:
                events = _receipt_loss_events(r)
                if events and recovered[r["id"]]:
                    total = 0
                    for delivery in recovered[r["id"]]:
                        previous = total
                        total += delivery["approved_m"]
                        events.append(dict(events[0],day=delivery["replacement_day"],
                            cost_cents=_amount(previous,r["unit_cents"])-_amount(total,r["unit_cents"]),
                            reason="Reposición sin cargo recibida",reviewer=delivery["reviewer"],
                            reversal=True,committed_cents=0,purchase_expense_day=None))
                result["receipt_losses"].extend(events)
            for key in ("unit_cents","loss_day","reversal_day","purchase_expense_day"):
                issue.pop(key)
            if user["role"] == "caja":
                issue.pop("whatsapp",None)
            expected,received,approved = issue.pop("qty_m"),issue.pop("received_m"),issue.pop("approved_m")
            issue.update(expected=inv.num(expected),received=None if received is None else inv.num(received),
                         approved=inv.num(approved),claim_qty=inv.num(paid))
            issue["missing"] = None if received is None else inv.num(max(0,expected-received))
            issue["rejected"] = None if received is None else inv.num(received-approved)
            issue["kind"] = "Rechazo" if (received or 0) > approved or (received is None and approved == 0) else "Faltante"
            issue["qty"] = inv.num(max(expected,received or 0)-approved)
            issue["status"] = ("Admitida" if issue["decision"] else "Denegada" if issue["decision"]==0
                               else "Resuelta" if issue["closed"] else "Pendiente")
            result["incidents"].append(issue)
    if user["role"] in WASTE_ROLES:
        for r in db.execute("""SELECT w.*,i.name item_name,i.unit,i.display_unit,i.display_unit_milli,i.area,
                  l.piece_milli,original.supplier AS claim_supplier,original.purchase_day AS claim_purchase_day,
                  original.supplier_lot AS claim_supplier_lot,
                  COALESCE((SELECT SUM(r.approved_m) FROM g_receipts r WHERE r.replacement_waste_id=w.id),0) AS replacement_received_m,
                  CASE WHEN EXISTS (SELECT 1 FROM g_receipts r WHERE r.replacement_waste_id=w.id
                                    AND ISNULL(r.approved_m,-1)<>0) THEN 1 ELSE 0 END AS replacement_sent
                  FROM g_wastes w JOIN inv_items i ON i.id=w.item_id LEFT JOIN inv_lots l ON l.id=w.lot_id
                  OUTER APPLY (SELECT TOP (1) r.supplier,r.supplier_lot,COALESCE(p.purchase_day,LEFT(p.created,10)) AS purchase_day
                      FROM g_receipts r LEFT JOIN g_lines line ON line.id=r.line_id
                      LEFT JOIN g_purchases p ON p.id=COALESCE(line.purchase_id,r.replacement_purchase_id)
                      WHERE r.lot_id=COALESCE(l.source_lot_id,l.id) ORDER BY r.id DESC) original
                  ORDER BY CASE WHEN w.status='Pendiente' THEN 0 ELSE 1 END,w.id DESC"""):
            if _accessible(user,r["area"],db):
                waste = _with_code(r,"ME")
                if waste.get("piece_milli"):
                    waste.update(display_unit=waste["display_unit"] or "piezas",display_unit_milli=waste["piece_milli"])
                waste["replacement_complete"]=waste.get("replacement_received_m",0)>=waste["qty_m"]
                waste["qty"] = inv.num(waste.pop("qty_m"))
                waste["has_cost"]=waste.pop("cost_cents",None) is not None
                waste.pop("expense_day",None)
                result["wastes"].append(waste)
    for r in db.execute("""SELECT a.id,a.kind,a.item_id,i.name item_name,i.area,a.message,a.created,a.closed
            FROM g_alerts a JOIN inv_items i ON i.id=a.item_id ORDER BY CASE WHEN a.closed IS NULL THEN 0 ELSE 1 END,a.id DESC"""):
        if _accessible(user,r["area"],db):
            result["alerts"].append(_with_code(r,"AL"))
    if user["role"] not in PURCHASE_ROLES:
        return result
    query = """SELECT p.*,u.name assignee FROM g_purchases p LEFT JOIN users u ON p.assignee_id=u.id"""
    assignee_args = ()
    if not admin:
        query += " WHERE p.assignee_id=?"
        assignee_args = (user["id"],)
    purchases = {}
    for r in db.execute(query+" ORDER BY p.id DESC",assignee_args):
        purchase = _with_code(r,"OC")
        purchase["purchase_day"] = purchase["purchase_day"] or purchase["created"][:10]
        purchase.update(lines=[], total_cents=0)
        purchases[r["id"]] = purchase
    if purchases:
        line_query = """SELECT l.purchase_id,l.item_id,i.name item_name,i.unit,i.display_unit,i.display_unit_milli,l.qty_m,l.unit_cents,l.piece_milli,
                               l.chicken_breast,l.chicken_leg,
                               CASE WHEN EXISTS (SELECT 1 FROM inv_portion_groups g WHERE g.base_id=l.item_id) THEN 1 ELSE 0 END AS is_chicken_quarter
                        FROM g_lines l JOIN inv_items i ON i.id=l.item_id"""
        if not admin:
            line_query += " JOIN g_purchases p ON p.id=l.purchase_id WHERE p.assignee_id=?"
        for r in db.execute(line_query+" ORDER BY l.id",assignee_args):
            purchase = purchases.get(r["purchase_id"])
            if purchase is None:
                continue
            line = dict(r)
            if line["piece_milli"]:
                line.update(display_unit=line["display_unit"] or "piezas",display_unit_milli=line["piece_milli"])
            line["qty"] = inv.num(line.pop("qty_m"))
            line["total_cents"] = _amount(r["qty_m"],r["unit_cents"])
            purchase["lines"].append(line)
            purchase["total_cents"] += line["total_cents"]
        if admin:
            pending = _pending_replacements(db)
            shipped = defaultdict(list)
            for row in db.execute("""SELECT replacement_purchase_id,replacement_for,replacement_waste_id,item_id,qty_m FROM g_receipts
                                      WHERE replacement_purchase_id IS NOT NULL
                                      AND (replacement_waste_id IS NULL OR ISNULL(approved_m,-1)<>0) ORDER BY id"""):
                shipped[row["replacement_purchase_id"]].append(dict(row,id=row["replacement_for"],waste_id=row["replacement_waste_id"],remaining_m=row["qty_m"]))
            for purchase in purchases.values():
                items = {line["item_id"]:line for line in purchase["lines"]}
                claims = shipped[purchase["id"]] if purchase["sent_at"] else [
                    claim for claim in pending
                    if purchase["status"] in ("Borrador","Aprobada")
                    and claim["supplier"].strip().lower()==(purchase["supplier"] or "").strip().lower()]
                purchase["replacements"] = [dict(items[claim["item_id"]],qty=inv.num(claim["remaining_m"]),claim=claim.get("id"),waste_id=claim.get("waste_id"))
                    for claim in claims if claim["item_id"] in items]
    result["purchases"] = list(purchases.values())
    if admin:
        result["budget"] = budget(db)
        result["schedule"] = _one(db,"SELECT run_time FROM g_settings WHERE id=1")[0]
        reports = {r["id"]:dict(_with_code(r,"INF"),count=0,lines=[]) for r in db.execute(
            "SELECT id,day,created,scheduled,purchase_id FROM g_reports ORDER BY id DESC")}
        for purchase in purchases.values():
            report=reports.get(purchase.get("shortage_report_id"))
            if report and purchase["sent_at"]:
                report.setdefault("sent_purchases",[]).append(purchase["code"])
        for r in db.execute("""SELECT s.*,i.name item_name,i.unit,i.display_unit,i.display_unit_milli FROM g_shortage s
                               JOIN inv_items i ON i.id=s.item_id ORDER BY i.name"""):
            report = reports[r["report_id"]]
            report["lines"].append({"item_id":r["item_id"],"item_name":r["item_name"],"unit":r["unit"],
                                    "display_unit":r["display_unit"], "display_unit_milli":r["display_unit_milli"],
                                    "available":inv.num(r["available_m"]),"minimum":inv.num(r["minimum_m"]),
                                    "suggested":inv.num(r["suggested_m"])})
            report["count"] += 1
        result["reports"] = list(reports.values())
    return result
