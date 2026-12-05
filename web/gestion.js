/* Compras, recepción y supervisión. */
(() => {
  const rows = key => S[key] || [];
  const e = value => h(value == null ? "" : String(value));
  const admin = () => S.user.role === "admin";
  const label = (prefix,id) => prefix + String(id).padStart(4, "0");
  const money = cents => cash(cents / 100);
  const cents = soles => Math.round(Number(soles) * 100);
  const date = value => value ? String(value).slice(0,10).split("-").reverse().join("/") : "—";
  const when = value => value ? date(value) + " " + String(value).slice(11,16) : "—";
  const muted = value => '<span class="muted">'+e(value)+'</span>';
  const sub = value => '<div class="muted">'+e(value)+'</div>';
  const actions = (...buttons) => '<div class="actions">'+buttons.filter(Boolean).join("")+'</div>';
  const qtyAttrs = 'required min="1" step="1"';
  const numberAttrs = 'min="0" step="0.01"';
  const stack = (...parts) => '<div class="stack">'+parts.filter(Boolean).join("")+'</div>';
  const item = id => rows("items").find(x=>x.id === id);
  const qtyText = (record,value) => formatStockQuantity(record.item_name||record.name,record.unit,value,record);
  const itemOptions = () => rows("items").map(x=>[x.id,`${x.code} · ${x.name} (${stockMeasure(x.name,x.unit,x).unit})`]);
  const note = value => '<p class="muted">'+e(value)+'</p>';
  const metric = (name,value) => '<div class="metric"><span class="muted">'+e(name)+'</span><div class="value">'+e(value)+'</div></div>';
  const group = (...metrics) => '<div class="metrics">'+metrics.join("")+'</div>';
  const canReceive=()=>["admin","recepcion"].includes(S.user.role);
  const canDecideReceipt=()=>["admin","caja"].includes(S.user.role);
  const purchaseLotCode=day=>"LC-"+day.replaceAll("-","");
  const replacementRef=row=>row.waste_id||row.replacement_waste_id?
    label("ME",row.waste_id||row.replacement_waste_id):label("INC",row.claim||row.replacement_for);
  let receiptLot="";
  let supplierArea="";

  function supplierForm(contact){
    const areas=S.areas||[];
    const assignment='<fieldset class="full"><legend>Áreas del proveedor</legend>'+areas.map((area,i)=>
      `<label class="check"><input type="checkbox" name="supplier_area_${i}" ${contact?.areas.includes(area)?"checked":""}> ${e(area)}</label>`).join("")+'</fieldset>';
    modal(contact?"Editar proveedor":"Registrar proveedor",
      input("supplier","Nombre","text",contact?.supplier||"","required maxlength=100")+
      input("whatsapp","Teléfono de WhatsApp","tel",contact?"+"+contact.whatsapp:"","required maxlength=40")+
      input("account_email","Correo de la cuenta del proveedor","email",contact?.account_email||"","maxlength=254")+assignment,
      async values=>{
        await run("gestion.supplier_save",{supplier:values.supplier,whatsapp:values.whatsapp,account_email:values.account_email,
          ...(contact?{original:contact.supplier}:{}),areas:areas.filter((_,i)=>values["supplier_area_"+i])},"Proveedor guardado");
        suppliers();
      },"Guardar proveedor");
  }

  function suppliers(){
    const areas=S.areas||[];
    const contacts=rows("suppliers").filter(contact=>!supplierArea||contact.areas.includes(supplierArea));
    const dialog=modal("Proveedores",'<div class="full">'+actions(
      select("supplier_area_filter","Área",[["","Todas"],...areas.map(area=>[area,area])],supplierArea),
      button("Registrar proveedor",()=>supplierForm(null),"primary"))+
      table(["Proveedor","WhatsApp","Áreas",""],contacts.map(contact=>[
        e(contact.supplier)+sub(contact.account_email||"Sin cuenta vinculada"),e("+"+contact.whatsapp),e(contact.areas.join(", ")||"Sin área asignada"),
        button("Editar",()=>supplierForm(contact))+button("Ver catálogo",()=>supplierCatalog(contact))
      ]),"No hay proveedores para esta vista.")+'</div>',null);
    dialog.querySelector('[name="supplier_area_filter"]').onchange=event=>{
      supplierArea=event.target.value;
      suppliers();
      dialog.querySelector('[name="supplier_area_filter"]').focus();
    };
  }

  function supplierCatalog(contact){
    const data=Object.entries(contact.prices||{}).map(([id,price])=>[item(Number(id)),price]);
    modal("Catálogo · "+contact.supplier,actions(button("Registrar insumos",()=>registerSupplierItems(contact),"primary"))+
      table(["Insumo","Precio unitario"],data.map(([i,price])=>
        [e(i?.name),price==null?muted("Precio pendiente"):e(money(price)+" / "+i?.unit)]),"El catálogo aún no tiene insumos registrados."),null);
  }

  function registerSupplierItems(contact){
    const options=rows("items").filter(i=>(!contact.areas.length||contact.areas.includes(i.area))&&!Object.hasOwn(contact.prices||{},i.id));
    const list=table(["Insumo","Área","Precio inicial"],options.map(i=>[
      `<label class="check"><input type="checkbox" name="item_${i.id}" data-catalog-item="${i.id}"> ${e(i.name)}</label>`,e(i.area),
      `<label><input type="number" name="price_${i.id}" aria-label="Precio inicial de ${e(i.name)}" min="0.01" step="0.01" disabled> / ${e(i.unit)}</label>`
    ]),"Todos los insumos de estas áreas ya figuran en el catálogo.");
    const dialog=modal("Registrar insumos · "+contact.supplier,
      note("Marca los insumos que vende. Puedes indicar el precio inicial o dejarlo pendiente para que el proveedor lo publique.")+
      (!contact.areas.length?note("Las áreas del proveedor se asignarán según los insumos que elijas."):"")+list,
      options.length?async v=>{
        const items=options.filter(i=>v[`item_${i.id}`]).map(i=>({item_id:i.id,
          unit_cents:v[`price_${i.id}`]?cents(v[`price_${i.id}`]):null}));
        if(!items.length)throw Error("Marca al menos un insumo.");
        await run("gestion.register_supplier_items",{supplier:contact.supplier,items},"Catálogo registrado");
        supplierCatalog(rows("suppliers").find(p=>p.supplier===contact.supplier)||contact);
      }:null,"Guardar catálogo");
    dialog.querySelector('form').addEventListener('change',event=>{
      const id=event.target.dataset.catalogItem;
      if(id)event.currentTarget.elements[`price_${id}`].disabled=!event.target.checked;
    });
  }

  pages["catalogo-proveedor"]=()=>{
    const profile=S.supplier_profile;
    if(!profile)return panel("Mi catálogo",note("Administración debe vincular tu correo a un proveedor."));
    return panel(profile.supplier,table(["Insumo","Área","Precio unitario","Acciones"],rows("supplier_items").map(i=>[
      e(i.name),e(i.area),i.unit_cents?e(money(i.unit_cents)+" / "+i.unit):muted(i.catalog_item_id?"Precio pendiente":"Sin ofrecer"),
      actions(button(i.unit_cents?"Editar precio":i.catalog_item_id?"Publicar precio":"Ofrecer insumo",()=>modal(i.name,
        input("price","Precio (S/) por "+i.unit,"number",i.unit_cents?i.unit_cents/100:"",'required min="0.01" step="0.01"'),
        v=>run("gestion.supplier_price",{item_id:i.id,unit_cents:cents(v.price)},"Precio actualizado"))),
        i.catalog_item_id?button("Dejar de ofrecer",()=>modal(i.name,note("El insumo dejará de aparecer en las nuevas cotizaciones."),
          ()=>run("gestion.supplier_price",{item_id:i.id,remove:true},"Insumo retirado"))):""),
    ]),"Administración debe asignar las áreas en las que vendes insumos."));
  };

  function purchaseWhatsApp(p){
    const contact=rows("suppliers").find(x=>x.supplier.trim().toLowerCase()===p.supplier?.trim().toLowerCase());
    if(!contact||!p.lines.length||p.status==="Rechazada")return "";
    const message=[`Hola, ${contact.supplier}. Somos Juniors Pollos y Parrillas.`,
      `Te compartimos el pedido ${p.code} del ${date(purchaseDayOf(p))}.`,"",
      ...p.lines.map(line=>`• ${line.item_name} - ${purchaseQuantity(line)} a cobrar`),
      ...(p.replacements||[]).map(line=>`• ${line.item_name} - ${qtyText(line,line.qty)} adicionales sin cargo (${replacementRef(line)})`),
      "","Por favor, confirma la disponibilidad. Gracias."].join("\n");
    return `<a class="btn secondary" href="https://wa.me/${e(contact.whatsapp)}?text=${e(encodeURIComponent(message))}" target="_blank" rel="noopener noreferrer">Enviar por WhatsApp</a>`;
  }

  function confirmAction(title, text, action, payload, submit, message) {
    modal(title,note(text),()=>run("gestion."+action,payload,message),submit);
  }

  function newReceipt() {
    const dialog=modal("Registrar entrega",select("item_id","Insumo",itemOptions())+
      input("supplier","Proveedor","text","","required maxlength=100")+
      input("qty","Cantidad prevista","number","",qtyAttrs)+
      input("cost","Costo unitario (S/)","number","",numberAttrs+" required")+
      note("La entrega quedará pendiente de revisión. El stock aumenta al aprobar las unidades recibidas."),
      v=>{
        const selected=item(Number(v.item_id));
        return run("gestion.receipt",{item_id:v.item_id,supplier:v.supplier,
          qty:stockQuantityPayload(selected?.name,selected?.unit,v.qty,selected),unit_cents:cents(v.cost)},"Entrega registrada");
      },
      "Registrar entrega");
    const form=dialog.querySelector("form");
    const itemField=form.elements.namedItem("item_id");
    const update=()=>{
      const selected=item(Number(itemField.value));
      const field=form.elements.namedItem("qty");
      const displayUnit=stockMeasure(selected?.name,selected?.unit,selected).unit;
      field.closest("label").querySelector("span").textContent=displayUnit?`Cantidad prevista (${displayUnit})`:"Cantidad prevista";
      form.elements.namedItem("cost").closest("label").querySelector("span").textContent=
        selected?`Costo por ${selected.unit} (S/)`:"Costo unitario (S/)";
      setItemQuantityStep(field,selected?.name,false,null,selected);
    };
    itemField.addEventListener("change",update);
    update();
  }

  function reviewReceipt(r, approve) {
    const verb=approve?"Aprobar recepción":"Rechazar recepción";
    const summary=[r.purchase_id?label("OC",r.purchase_id):r.code,r.supplier,
      r.item_code,r.item_name,`${purchaseQuantity(r)} previstos`].filter(Boolean).join(" · ");
    const cost=r.unit_cents!=null?note(`Costo por ${r.unit} ${money(r.unit_cents)}`):"";
    const purchaseLot=r.purchase_day?input("purchase_lot_display","Lote de compra","text",
      `${purchaseLotCode(r.purchase_day)} · ${date(r.purchase_day)}`,"readonly"):"";
    const unit=stockMeasure(r.item_name,r.unit,r).unit;
    const value=stockInputValue(r.item_name,r.unit,r.qty,r);
    const step=quantityInputStep(r.item_name,r,value);
    const ingredient=item(r.item_id);
    const chicken=approve&&!r.piece_milli&&(r.chicken_breast!=null||ingredient?.chicken_parts||item(ingredient?.base_id)?.chicken_parts);
    const cuts=chicken?`<fieldset><legend>Cortes del mismo insumo</legend>
      ${input("pecho","Cuartos de pecho aprobados","number",r.chicken_breast??0,'min="0" step="1" required')}
      ${input("pierna","Cuartos de pierna aprobados","number",r.chicken_leg??0,'min="0" step="1" required')}
      ${note(r.chicken_breast!=null?"La suma debe coincidir con la cantidad en buen estado.":
        `Cada unidad aprobada equivale a ${ingredient?.factor||1} cuarto(s). Los cuartos restantes quedarán sin clasificar.`)}</fieldset>`:"";
    const received=input("received",`Cantidad entregada (${unit})`,"number",value,`required min="0" step="${step}"`);
    const approval=approve?input("approved",`Cantidad en buen estado (${unit})`,"number",value,
      `required min="${step==="any"?0:step}" max="${e(value)}" step="${step}"`)+
      input("expiry",r.perishable?"Vencimiento del lote aprobado":"Vencimiento, si corresponde","date","",r.perishable?"required":""):"";
    const dialog=modal(`${verb} · ${r.item_name}`,note(summary)+cost+purchaseLot+received+approval+cuts+
      (r.replacement_for||r.replacement_waste_id?note("Reposición sin cargo · "+replacementRef(r)+". La cantidad comprada tiene su propio renglón."):"")+
      input("supplier_lot","Lote indicado por el proveedor (si figura)","text",r.supplier_lot||"","maxlength=100")+
      input("reason",approve?"Motivo si hay faltantes o unidades rechazadas":"Motivo del rechazo","text","",
        approve?"maxlength=500":"required maxlength=500")+
      note(approve?"Solo la cantidad aprobada ingresará al stock. Las diferencias quedarán como solicitudes pendientes.":
        "Caja o Administración revisará el motivo de rechazo."),
      async v=>{
        const chicken_cuts=chicken&&(Number(v.pecho)>0||Number(v.pierna)>0)?{pecho:v.pecho,pierna:v.pierna}:undefined;
        await run("gestion.receive",{id:r.id,version:r.version,received:stockQuantityPayload(r.item_name,r.unit,v.received,r,r.qty),
          approved:stockQuantityPayload(r.item_name,r.unit,approve?v.approved:"0",r,r.qty),expiry:v.expiry,reason:v.reason,supplier_lot:v.supplier_lot,chicken_cuts},
          approve?"Recepción aprobada · stock actualizado":"Solicitud de rechazo registrada");
        const issue=rows("incidents").find(x=>x.receipt_id===r.id);
        if(issue&&canReceive()) supplierWhatsApp(issue);
      },verb);
    dialog.querySelector("form").addEventListener("input",event=>{
      const field=event.target;
      if(["received","approved"].includes(field.name)){
        setItemQuantityStep(field,r.item_name,field.name==="received",value,r);
      }
    });
  }

  function supplierWhatsApp(issue, edit=false) {
    const reference=[label("RC",issue.receipt_id),issue.purchase_id&&label("OC",issue.purchase_id)].filter(Boolean).join(" · ");
    const differences=[
      issue.rejected>0&&`Rechazado: ${qtyText(issue,issue.rejected)}.`,
      issue.missing>0&&`Faltante: ${qtyText(issue,issue.missing)}.`,
      issue.rejected==null&&`Cantidad observada: ${qtyText(issue,issue.qty)}.`,
    ].filter(Boolean);
    const message=[
      `Hola, ${issue.supplier}. Somos Juniors Pollos y Parrillas.`,
      `Registramos una observación en la recepción ${reference}.`,
      `Insumo: ${issue.item_code} · ${issue.item_name}.`,
      issue.purchase_day?`Lote de compras: ${purchaseLotCode(issue.purchase_day)}.`:"",
      issue.supplier_lot?`Lote del proveedor: ${issue.supplier_lot}.`:"",
      ...differences,
      `Motivo: ${issue.reason}`,
      "Adjuntamos el informe de recepción. Por favor, confirma si puedes reponer las unidades o reembolsar el importe. Gracias.",
    ].filter(Boolean).join("\n");
    const title="Notificar al proveedor por WhatsApp";
    const preview=note(issue.supplier+" · "+reference)+
      `<label class="field full"><span>Mensaje</span><textarea rows="7" readonly>${e(message)}</textarea></label>`;
    if(issue.whatsapp&&!edit){
      const url=`https://wa.me/${issue.whatsapp}?text=${encodeURIComponent(message)}`;
      modal(title,preview+note(`WhatsApp del proveedor +${issue.whatsapp}`)+actions(
        button("Guardar informe en PDF",()=>printIncident(issue)),
        `<a class="btn primary" href="${e(url)}" target="_blank" rel="noopener noreferrer">Abrir WhatsApp</a>`,
        button("Cambiar número",()=>supplierWhatsApp(issue,true),"link"))+
        note("Guarda el PDF y adjúntalo en el chat del proveedor."),null);
      return;
    }
    modal(title,preview+button("Guardar informe en PDF",()=>printIncident(issue))+input("whatsapp","Número de WhatsApp con código de país","tel",
      issue.whatsapp?`+${issue.whatsapp}`:"",'required maxlength="40" placeholder="+51"'),
      async v=>{
        await run("gestion.supplier_whatsapp",{id:issue.id,whatsapp:v.whatsapp},"WhatsApp del proveedor guardado");
        const updated=rows("incidents").find(x=>x.id===issue.id);
        if(updated&&canReceive()) supplierWhatsApp(updated);
      },"Guardar número");
  }

  function printIncident(x){
    const fields=[
      ["Proveedor",x.supplier],["Fecha de revisión",when(x.created)],["Responsable de recepción",x.actor],
      ["Solicitud",x.code],["Recepción",label("RC",x.receipt_id)],
      ["Orden de compra",x.purchase_id?label("OC",x.purchase_id):"Entrega manual"],
      ["Lote de compras",x.purchase_day?purchaseLotCode(x.purchase_day):"No aplica"],
      ["Lote del proveedor",x.supplier_lot||"Sin dato"],
      ["Lote de las unidades aprobadas",x.lot_id?label("LT",x.lot_id):"No ingresó al inventario"],
      ["Vencimiento registrado",x.expiry?date(x.expiry):"Sin dato"],
      ["Insumo",x.item_code+" · "+x.item_name],["Área",x.area],
      ["Cantidad pedida",qtyText(x,x.expected)],["Cantidad entregada",x.received==null?"Sin dato":qtyText(x,x.received)],
      ["Cantidad aprobada",qtyText(x,x.approved)],["Cantidad rechazada",x.rejected==null?qtyText(x,x.claim_qty):qtyText(x,x.rejected)],
      ["Cantidad faltante",x.missing==null?"Sin dato":qtyText(x,x.missing)],
      ["Motivo de la observación",x.reason],
    ];
    printDocument(x.code,`<header class="purchase-print-heading"><p>Juniors · Pollos y parrillas</p>
      <h1>Informe de recepción ${e(x.code)}</h1></header>`+
      table(["Dato","Detalle"],fields.map(([name,value])=>[e(name),e(value)])));
  }

  function manageSupplierResponse(issue){
    const refundPending=issue.supplier_outcome==="refund";
    if(refundPending){
      modal("Reembolso recibido · "+issue.code,note(issue.supplier+" · "+issue.item_name)+
        input("amount","Importe recibido (S/)","number",issue.rejected_cost_cents/100,
          `required min="0.01" max="${issue.rejected_cost_cents/100}" step="0.01"`)+
        input("reference","Referencia del abono","text","","maxlength=120"),
        v=>run("gestion.supplier_resolution",{id:issue.id,outcome:"refund_received",cents:cents(v.amount),reference:v.reference},
          "Reembolso ingresado a la jornada de caja"),"Confirmar ingreso");
      return;
    }
    const options=[...(issue.claim_qty>0?[["replacement","Se enviará en la siguiente compra"]]:[]),
      ...(issue.rejected_cost_cents>0?[["refund","El proveedor hará un reembolso"]]:[]),
      ["declined","El proveedor rechazó la solicitud"]];
    modal("Respuesta del proveedor · "+issue.code,note(issue.supplier+" · "+issue.item_name)+
      select("outcome","Respuesta",[["","Selecciona una opción"],...options])+
      input("resolution","Detalle o referencia de la respuesta","text","","required maxlength=500"),
      v=>run("gestion.supplier_resolution",{id:issue.id,outcome:v.outcome,resolution:v.resolution},"Respuesta guardada"));
  }

  function supplierStatus(issue){
    if(issue.supplier_outcome==="replacement")return issue.recovered>=issue.claim_qty?"Reposición recibida":
      issue.recovered>0?"Reposición parcial":"Reposición pendiente";
    if(issue.supplier_outcome==="refund")return issue.refund_cents?"Reembolso recibido":"Reembolso pendiente";
    if(issue.supplier_outcome==="declined")return "Proveedor rechazó";
    return issue.status;
  }

  function resolveIncident(x,approve) {
    const verb=approve?"Admitir rechazo":"Denegar rechazo";
    modal(verb+" · "+x.code,note(x.supplier+" · "+x.item_name+" · "+qtyText(x,x.qty)+". "+x.reason)+
      note(approve?"Se cerrará la solicitud.":"La cantidad pendiente volverá a revisión de Recepción.")+
      input("resolution","Motivo de la decisión","text","","required maxlength=500"),
      v=>run("gestion.resolve",{id:x.id,approve,resolution:v.resolution},approve?"Rechazo admitido":"Rechazo denegado"),verb);
  }

  function receiptTable(deliveries) {
    return table(["Producto","Cantidad prevista","Revisión","Acciones"],deliveries.map(r=>[
      `<strong>${e(r.item_name)}</strong>`+sub([r.item_code,r.area,r.code,r.purchase_id?label("OC",r.purchase_id):null,r.supplier].filter(Boolean).join(" · "))+
        (r.chicken_breast!=null?sub(purchaseQuantity(r)):""),
      e(qtyText(r,r.qty))+(r.replacement_for||r.replacement_waste_id?sub("Reposición sin cargo · "+replacementRef(r)):""),
      badge(r.status)+(r.approved!==null?sub((r.received!=null?qtyText(r,r.received)+" entregados · ":"")+
        qtyText(r,r.approved)+" aprobados")+sub(when(r.reviewed_at)+" · "+r.reviewer):""),
      r.status==="Pendiente"&&canReceive()?actions(
        button("Aprobar recepción",()=>reviewReceipt(r,true),"primary"),
        button("Rechazar recepción",()=>reviewReceipt(r,false))
      ):(r.lot_id?muted(label("LT",r.lot_id)+(r.expiry?" · Vence "+date(r.expiry):"")):""),
    ]),"Las entregas pendientes de validación aparecerán aquí.");
  }

  function receiptGroups(deliveries) {
    const groups=new Map();
    for(const receipt of deliveries){
      const id=receipt.purchase_day||"manual";
      if(!groups.has(id))groups.set(id,[]);
      groups.get(id).push(receipt);
    }
    const order=[...groups.keys()].sort().reverse();
    return order.map(id=>{
      const list=groups.get(id);
      const done=list.filter(r=>r.status!=="Pendiente").length;
      const title=id==="manual"?"Entregas manuales":`${purchaseLotCode(id)} · ${date(id)}`;
      const subtitle=`${done} de ${list.length} renglones revisados`;
      return `<section><h3>${e(title)}</h3>${note(subtitle)}${receiptTable(list)}</section>`;
    }).join("");
  }

  pages.recepcion = () => {
    const all=rows("receipts");
    const days=[...new Set(all.map(r=>r.purchase_day).filter(Boolean))].sort().reverse();
    const options=[["","Todos los lotes"],...days.map(d=>[d,purchaseLotCode(d)+" · "+date(d)])];
    if(all.some(r=>!r.purchase_day))options.push(["manual","Entregas manuales"]);
    if(!options.some(([id])=>id===receiptLot))receiptLot="";
    const matches=r=>!receiptLot||(r.purchase_day||"manual")===receiptLot;
    const deliveries=all.filter(matches);
    const issues=rows("incidents").filter(matches);
    return stack(group(metric("Pendientes de revisión",deliveries.filter(x=>x.status==="Pendiente").length),
      metric("Solicitudes pendientes",issues.filter(x=>!x.closed).length)),
      panel("Entregas de proveedores",stack('<div class="actions">'+select("receipt_lot","Buscar por lote",options,receiptLot)+'</div>',
        deliveries.length?receiptGroups(deliveries):receiptTable([])),
        canReceive()?button("Registrar entrega",newReceipt,"primary"):""),
      panel("Solicitudes de rechazo y diferencias",table(["Solicitud","Insumo y proveedor","Diferencia","Motivo y seguimiento","Estado"],issues.map(x=>[
        e(x.code)+sub(x.kind)+sub([x.purchase_id?label("OC",x.purchase_id):"",label("RC",x.receipt_id)].filter(Boolean).join(" · "))+
        sub(when(x.created)+" · "+x.actor),e(x.item_name)+sub(x.supplier),e(qtyText(x,x.qty))+
        (x.missing!=null?sub(qtyText(x,x.missing)+" faltantes · "+qtyText(x,x.rejected)+" rechazados"):""),e(x.reason)+
        (x.resolution?sub(x.resolution)+sub(when(x.closed)+" · "+x.closer):""),
        actions(badge(supplierStatus(x)),button("PDF por insumo",()=>printIncident(x)),
          canDecideReceipt()&&!x.supplier_outcome&&x.decision!==0?button("Registrar respuesta",()=>manageSupplierResponse(x),"primary"):"",
          canDecideReceipt()&&x.supplier_outcome==="refund"&&!x.refund_cents?button("Reembolso recibido",()=>manageSupplierResponse(x),"primary"):"",
          canDecideReceipt()&&!x.closed?button("Denegar solicitud interna",()=>resolveIncident(x,false)):"",
          canReceive()?button("Notificar por WhatsApp",()=>supplierWhatsApp(x)):"")
      ]),"Aún no se han registrado diferencias de recepción.")));
  };

  function wasteMeasure(item,lot){
    return lot.piece_milli?{...item,display_unit:item.display_unit||"piezas",display_unit_milli:lot.piece_milli}:item;
  }
  function newWaste() {
    const assigned=S.inventory_access_areas;
    const availableItems=new Map(rows("items").filter(i=>admin() || assigned.includes(i.area)).map(i=>[i.id,i]));
    const stockLots=new Map();
    for(const lot of rows("lots")){
      const i=availableItems.get(lot.item_id);
      if(!i||stockUsableValue(i.name,i.unit,lot.available,wasteMeasure(i,lot))<=0)continue;
      if(!stockLots.has(i.id))stockLots.set(i.id,[]);
      stockLots.get(i.id).push(lot);
    }
    if(!stockLots.size){
      toast("No hay lotes con existencias disponibles para reportar una merma.",true);
      return;
    }
    const options=[...availableItems.values()].filter(i=>stockLots.has(i.id)).map(i=>[i.id,`${i.code} · ${i.name}`]);
    const calendarToday=S.calendar_today||S.today;
    const activeDay=S.today;
    const latestDate=calendarToday>activeDay?calendarToday:activeDay;
    const todayButton=calendarToday!==activeDay?button(`Usar la fecha de hoy (${date(calendarToday)})`,()=>{
      dateField.value=calendarToday;
      dateField.setCustomValidity("");
    },"link"):"";
    const dialog=modal("Reportar merma",select("item_id","Insumo afectado",[["","Selecciona un insumo"],...options])+
      select("lot","Lote afectado",[])+
      input("qty","Cantidad afectada","number","",qtyAttrs)+
      input("occurred_on","Fecha de la merma","date",activeDay,'required max="'+e(latestDate)+'"')+todayButton+
      input("reason","Motivo y detalle del descarte","text","","required maxlength=500")+
      note("La cantidad quedará reservada hasta que Administración revise la solicitud."),
      v=>{
        const selected=item(Number(v.item_id));
        const lot=stockLots.get(selected?.id)?.find(x=>x.id===Number(v.lot));
        if (!lot) throw Error("Selecciona un lote con existencias.");
        const qty=stockQuantityPayload(selected.name,selected.unit,v.qty,wasteMeasure(selected,lot));
        if(lot.piece_milli)qty.piece=true;
        return run("gestion.waste",{item_id:lot.item_id,lot_id:lot.id,qty,occurred_on:v.occurred_on,reason:v.reason},"Merma reportada");
      },"Enviar a revisión");
    const form=dialog.querySelector("form");
    const dateField=form.elements.namedItem("occurred_on");
    dateField.addEventListener("input",()=>{
      const future=dateField.value>calendarToday&&dateField.value!==activeDay;
      dateField.setCustomValidity(future?"Selecciona hoy, una fecha anterior o la fecha de la jornada activa.":"");
    });
    const itemField=form.elements.namedItem("item_id");
    const lotField=form.elements.namedItem("lot");
    const quantityField=form.elements.namedItem("qty");
    const quantityLabel=quantityField.closest("label").querySelector("span");
    itemField.required=lotField.required=true;
    const updateLimit=()=>{
      const selected=item(Number(itemField.value));
      const lot=stockLots.get(selected?.id)?.find(x=>x.id===Number(lotField.value));
      quantityField.value="";
      quantityField.disabled=!lot;
      if(!lot){
        quantityLabel.textContent="Cantidad afectada";
        return;
      }
      const measure=wasteMeasure(selected,lot);
      quantityField.max=stockUsableValue(selected.name,selected.unit,lot.available,measure);
      quantityLabel.textContent=`Cantidad afectada (${stockMeasure(selected.name,selected.unit,measure).unit})`;
      setItemQuantityStep(quantityField,selected.name,false,null,measure);
    };
    const updateLots=()=>{
      const selected=item(Number(itemField.value));
      const lots=stockLots.get(selected?.id)||[];
      lotField.disabled=!lots.length;
      lotField.replaceChildren(new Option(lots.length?"Selecciona un lote":"Selecciona primero un insumo",""),...lots.map(lot=>
        new Option(`${lot.code}${lot.chicken_cut?" · "+lot.chicken_cut:""} · ${qtyText(wasteMeasure(selected,lot),lot.available)} disponibles${lot.piece_milli?" · "+fmt(lot.piece_milli*gramsFactor(selected)/1000)+" g por pieza":""} · ${lot.expiry?"Vence "+date(lot.expiry):"Sin vencimiento"}`,lot.id)));
      updateLimit();
    };
    itemField.addEventListener("change",updateLots);
    lotField.addEventListener("change",updateLimit);
    updateLots();
  }

  function wasteQuantity(waste) {
    const size=waste.display_unit_milli;
    const measure=size&&Math.round(waste.qty*1000)%size?{...waste,display_unit_milli:null}:waste;
    return qtyText(measure,waste.qty);
  }

  function reviewWaste(x,approve) {
    const verb=approve?"Aprobar":"Rechazar";
    const lot=x.lot_id?" del lote "+label("LT",x.lot_id):"";
    const summary=wasteQuantity(x)+" de "+x.item_name+lot+". "+x.reason+".";
    if(approve){
      modal(verb+" "+x.code,note(summary)+
        note("La aprobación descuenta las unidades del lote. El costo se cargará en Caja cuando registres que el proveedor no reconoció la merma.")+
        input("amount","Costo total si el lote carece de precio (S/)","number","",numberAttrs),
        v=>run("gestion.review_waste",{id:x.id,approve,cost_cents:v.amount?cents(v.amount):null},"Merma aprobada"),verb);
    }else{
      confirmAction(verb+" "+x.code,summary+" La cantidad reservada se liberará.",
        "review_waste",{id:x.id,approve},verb,"Merma rechazada");
    }
  }

  function wasteSupplierAnswer(x){
    modal("¿El proveedor reconoció el mal estado? · "+x.code,
      note([x.lot_id?"Lote de inventario "+label("LT",x.lot_id):"",x.claim_purchase_day?purchaseLotCode(x.claim_purchase_day):"",
        x.claim_supplier||"Sin proveedor de compra vinculado",x.claim_supplier_lot?"Lote del proveedor "+x.claim_supplier_lot:""].filter(Boolean).join(" · "))+
      select("answer","Respuesta",[["","Selecciona una respuesta"],["yes","Sí"],["no","No"]],x.supplier_recognized==null?"":x.supplier_recognized?"yes":"no")+
      (!x.has_cost?input("cost","Costo total de la merma si la respuesta es No (S/)","number","",numberAttrs):"")+
      note(x.claim_supplier?"Si responde Sí, se añadirá una reposición sin cargo en la siguiente compra al mismo proveedor que incluya este insumo.":
        "Puedes guardar la respuesta. La reposición requiere que el lote tenga un proveedor de compra vinculado.")+
      (x.replacement_sent?note("Cambiar a No cancela la reposición pendiente en Recepción."):""),
      v=>{
        if(!v.answer)throw Error("Selecciona Sí o No.");
        return run("gestion.answer_waste_supplier",{id:x.id,approve:v.answer==="yes",previous:x.supplier_recognized,
          cost_cents:v.cost?cents(v.cost):null},"Respuesta guardada");
      });
  }

  pages.mermas = () => {
    const data=rows("wastes");
    return panel("Reportes de merma",table(["Reporte","Lote e insumo","Cantidad","Motivo","Estado",""],data.map(x=>[
      e(x.code)+sub(date(x.occurred_on||x.created))+sub("Registro: "+when(x.created)),e(x.item_name)+sub(x.lot_id?label("LT",x.lot_id):x.area),
      e(wasteQuantity(x)),e(x.reason)+sub(x.actor),badge(x.status)+(x.status==="Aprobada"?sub(
        x.supplier_recognized==null?"Respuesta pendiente":!x.supplier_recognized?"Pérdida registrada en Caja":
          x.replacement_complete?"Reposición recibida":x.replacement_sent?"Reposición enviada":x.claim_supplier?"Reposición sin cargo pendiente":"Reconocida · sin proveedor vinculado"):""),
      admin()&&x.status==="Pendiente"?actions(button("Aprobar",()=>reviewWaste(x,true)),button("Rechazar",()=>reviewWaste(x,false))):
        muted(x.reviewer)+(admin()&&x.status==="Aprobada"?actions(
          !x.replacement_received_m?button(x.supplier_recognized==null?"¿El proveedor reconoció el mal estado?":"Cambiar respuesta del proveedor",()=>wasteSupplierAnswer(x)):"",
          !x.replacement_sent?button("Deshacer aprobación",()=>confirmAction("Deshacer aprobación · "+x.code,
            "La merma volverá a Pendiente y sus unidades quedarán reservadas en el lote original.","undo_waste",{id:x.id},"Deshacer aprobación","La merma volvió a Pendiente")):""):"")
    ]),"Aún no se han reportado mermas."),button("Reportar merma",newWaste,"primary"));
  };

  const purchaseDayOf = purchase => purchase.purchase_day || purchase.created.slice(0,10);
  const purchaseQuantity = line => line.chicken_breast==null?qtyText(line,line.qty):
    `${line.qty} cuartos (${line.chicken_breast} de pecho y ${line.chicken_leg} de pierna)`;
  let selectedPurchaseDay="";
  const gramsFactor=i=>potatoStep(i.name||i.item_name,i.unit)?0:
    ["kg","kgs","kilo","kilos","kilogramo","kilogramos"].includes(i.unit.toLowerCase())?1000:
    ["g","gramo","gramos"].includes(i.unit.toLowerCase())?1:0;

  function purchaseForm(p, {day=S.calendar_today||S.today, source=null}={}) {
    const current=new Map((p?.lines||[]).map(x=>[x.item_id,x]));
    const options=admin()?rows("items").map(x=>({
      ...x,item_id:x.id,minimum:x.min_qty,
      critical:x.available<=x.min_qty,
    })).sort((a,b)=>Number(b.critical)-Number(a.critical)||a.name.localeCompare(b.name,"es")):
      p.lines.map(x=>({...x,name:x.item_name}));
    const delegables=[["","Sin asignar"],...rows("users").filter(x=>x.active&&["admin","caja"].includes(x.role)).map(x=>[x.id,x.name])];
    const assigned=admin()?select("assignee_id","Responsable delegado",delegables,p?.assignee_id||source?.assignee_id||""):"";
    const headers=["Insumo",...(admin()?["Existencias"]:[]),"Cantidad","Precio de referencia","Importe"];
    const lines = table(headers,options.map(x=>{
      const line=current.get(x.item_id);
      const n=x.item_id;
      const unit=stockMeasure(x.name,x.unit,x).unit;
      const factor=gramsFactor(x);
      const weight=line?(line.piece_milli?line.piece_milli*factor/1000:""):(factor?x.default_piece_grams??"":"");
      const value=stockInputValue(x.name,x.unit,line?.qty,line||x);
      const step=quantityInputStep(x.name,x,value||null);
      const chicken=!!(x.chicken_parts||x.is_chicken_quarter);
      const cuts=chicken?["pecho","pierna"].map((cut,index)=>
        `<label class="sub">Cuartos de ${cut} <input name="cut_${cut}${n}" data-purchase-cut="${n}" type="number" min="0" step="1" value="${e((index?line?.chicken_leg:line?.chicken_breast)??"")}" style="width:6em"></label>`).join(""):"";
      return [e(x.name)+sub(unit)+(!factor&&x.default_piece_grams?sub(`Peso habitual: ${fmt(x.default_piece_grams)} g`):""),
        ...(admin()?[badge(x.critical?"Crítico":"Normal")+sub(`${qtyText(x,x.available)} disponibles · mínimo ${qtyText(x,x.minimum)}`)]:[]),
        cuts+`<label><input aria-label="Cantidad de ${e(x.name)}" name="q${n}" data-purchase-qty="${n}" type="number" min="0" step="${step}" value="${e(value)}" ${chicken?"readonly":""} style="width:7em"> <span data-purchase-unit="${n}">${e(chicken?"cuartos en total":unit)}</span></label>`+
        (factor&&!chicken?`<label class="sub">Gramos por pieza <input aria-label="Gramos por pieza de ${e(x.name)}" name="w${n}" type="number" min="1" step="1" placeholder="Sin pesar" value="${e(weight)}" ${p?.sent_at&&line?'readonly':''} style="width:6em"></label>`:""),
        `<label><input aria-label="Costo de ${e(x.name)} por ${e(x.unit)}" name="c${n}" type="number" min="0" step="0.01" value="${e(line?line.unit_cents/100:"")}" style="width:7em"> / ${e(x.unit)}</label>`,
        `<output data-purchase-amount="${n}" aria-label="Importe de ${e(x.name)}">—</output><small class="sub" data-purchase-base="${n}"></small>`];
    }),"Agrega insumos al inventario para preparar la compra.");
    const lotDay=p?purchaseDayOf(p):source?purchaseDayOf(source):day;
    const dialog=modal(p?"Editar "+p.code:source?"Ampliar "+source.code:"Nueva hoja de compra",
      note(`Lote ${purchaseLotCode(lotDay)} · ${date(lotDay)}`)+
      (p&&p.sent_at?note("Los cambios se aplican a Recepción. Conserva las cantidades ya tramitadas y sus costos."):"")+
      input("supplier","Proveedor","text",p?.supplier||source?.supplier||"",'maxlength=100 list="purchase-suppliers"')+
      '<datalist id="purchase-suppliers">'+rows("suppliers").map(x=>`<option value="${e(x.supplier)}">${e(x.areas.join(", "))}</option>`).join("")+'</datalist>'+assigned+
      '<div class="full">'+note("El importe se calcula según la cantidad y el precio por kg, litro o unidad de referencia.")+lines+
      '<div class="total"><strong>Total de la compra</strong><output data-purchase-total aria-live="polite"></output></div></div>',
      v=>{
        const details=options.filter(x=>Number(v["q"+x.item_id])>0).map(x=>{
          const id=x.item_id,line=current.get(id);
          const unit_cents=cents(v["c"+id]||0);
          if(v["w"+id])return {item_id:id,qty:v["q"+id],piece_grams:v["w"+id],unit_cents};
          if(v["cut_pecho"+id]||v["cut_pierna"+id])return {item_id:id,qty:v["q"+id],unit_cents,
            chicken_cuts:{pecho:v["cut_pecho"+id]||0,pierna:v["cut_pierna"+id]||0}};
          return {item_id:id,qty:stockQuantityPayload(x.name,x.unit,v["q"+id],x,line?.qty),unit_cents};
        });
        const payload={supplier:v.supplier,lines:details};
        if (admin()) payload.assignee_id=v.assignee_id;
        if (p) { payload.id=p.id; payload.version=p.version; }
        else payload.purchase_day=lotDay;
        if (source) payload.source_purchase_id=source.id;
        return run(p?"gestion.edit_purchase":"gestion.purchase",payload,"Hoja de compra guardada");
      },"Guardar hoja");
    const byId=new Map(options.map(option=>[option.item_id,option]));
    const form=dialog.querySelector("form");
    const previews=options.map(option=>{
      const id=option.item_id;
      return {option,amount:form.elements[`q${id}`],price:form.elements[`c${id}`],weight:form.elements[`w${id}`],
        unit:form.querySelector(`[data-purchase-unit="${id}"]`),
        output:form.querySelector(`[data-purchase-amount="${id}"]`),base:form.querySelector(`[data-purchase-base="${id}"]`)};
    });
    const totalOutput=form.querySelector("[data-purchase-total]");
    function updateAmounts(){
      let total=0, pending=false;
      for(const {option,amount,price,weight,unit,output,base} of previews){
        const id=option.item_id;
        const qty=stockQuantityPayload(option.name,option.unit,amount.value,option,current.get(id)?.qty);
        const measure=stockMeasure(option.name,option.unit,option);
        const weighed=!!weight?.value;
        unit.textContent=option.chicken_parts||option.is_chicken_quarter?"cuartos en total":weighed?option.display_unit||"piezas":measure.unit;
        if(weighed)amount.step="1";
        const milli=weighed?Math.round(Number(amount.value)*Number(weight.value)*1000/gramsFactor(option)):
          typeof qty==="object"?Math.round(Number(qty.value)*(qty.unit_milli||1)):Math.round(Number(qty)*1000);
        base.textContent=milli>0&&(weighed||measure.factor!==1)?`${fmt(milli/1000)} ${option.unit}`:"";
        output.textContent="—";
        if(!(Number(amount.value)>0))continue;
        if(!price.value||!price.validity.valid||!amount.validity.valid||(weighed&&!weight.validity.valid)){pending=true;continue}
        const line=Math.floor((milli*cents(price.value)+500)/1000);
        output.textContent=money(line);
        if(weighed)base.textContent+=` · ${money(Math.round(cents(price.value)*Number(weight.value)/gramsFactor(option)))} por pieza`;
        total+=line;
      }
      totalOutput.textContent=money(total)+(pending?" · importe pendiente":"");
    }
    function loadQuote(){
      const name=form.elements.supplier.value.trim().toLowerCase();
      const prices=rows("suppliers").find(x=>x.supplier.toLowerCase()===name)?.prices;
      for(const {item_id:id} of options){
        const line=current.get(id), amount=form.elements[`q${id}`], price=form.elements[`c${id}`];
        const locked=p?.sent_at&&p.supplier.toLowerCase()===name&&line;
        const unavailable=prices!=null&&!locked&&!Object.hasOwn(prices,id);
        const breast=form.elements["cut_pecho"+id],leg=form.elements["cut_pierna"+id];
        amount.readOnly=!!breast||unavailable;
        if(breast)breast.readOnly=leg.readOnly=unavailable;
        price.readOnly=!!locked;
        if(prices!=null&&(!line||p.supplier.toLowerCase()!==name))price.value=prices[id]!=null?prices[id]/100:"";
      }
    }
    form.elements.supplier.addEventListener("input",loadQuote);
    loadQuote();
    form.addEventListener("input",event=>{
      const field=event.target;
      if(field.dataset.purchaseCut){
        const id=field.dataset.purchaseCut;
        form.elements["q"+id].value=Number(form.elements["cut_pecho"+id].value)+Number(form.elements["cut_pierna"+id].value);
      }
      if(field.dataset.purchaseQty){
        const id=Number(field.dataset.purchaseQty);
        const selected=byId.get(id);
        const previous=stockInputValue(selected.name,selected.unit,current.get(id)?.qty,selected);
        setItemQuantityStep(field,selected.name,true,previous||null,selected);
      }
      updateAmounts();
    });
    updateAmounts();
  }

  function purchaseDetails(p) {
    const details=table(["Insumo","Cantidad","Costo unitario","Importe"],p.lines.map(l=>[
      e(l.item_name),e(purchaseQuantity(l)),e(money(l.unit_cents)+" / "+l.unit),e(money(l.total_cents))]),"Sin renglones.");
    modal("Detalle de "+p.code,'<div class="full">'+note((p.supplier||"Proveedor pendiente")+" · "+p.status)+
      details+purchaseReplacementSummary(p)+note("Total "+money(p.total_cents))+
      actions(button("Exportar PDF",()=>printPurchases(purchaseDayOf(p),[p],p.code),"primary"),
        button("Exportar CSV",()=>downloadPurchase(p)),purchaseWhatsApp(p))+'</div>',null);
  }

  function purchaseReplacementSummary(p){
    const replacements=p.replacements||[];
    if(!replacements.length)return "";
    const grouped=new Map();
    for(const line of replacements){
      if(!grouped.has(line.item_id))grouped.set(line.item_id,{line,qty:0,claims:[]});
      const entry=grouped.get(line.item_id);
      entry.qty+=line.qty;
      entry.claims.push(replacementRef(line));
    }
    return '<p><strong>Reposiciones sin cargo</strong></p>'+
      table(["Insumo","Compra","Reposición","Total a entregar","Solicitud"],[...grouped.values()].map(({line,qty,claims})=>{
        const purchased=p.lines.find(x=>x.item_id===line.item_id).qty;
        return [e(line.item_name),e(qtyText(line,purchased)),e(qtyText(line,qty)),
          e(qtyText(line,purchased+qty)),e(claims.join(", "))];
      }))+(p.sent_at?"":note("Se vinculan al confirmar la primera compra que coincida con el proveedor y el insumo."));
  }

  function downloadPurchase(p) {
    const sheet = [
      ["Orden","Fecha","Proveedor","Estado"],[p.code,when(p.created),p.supplier,p.status],[],
      ["Insumo","Unidad","Cantidad","Unidad de cotización","Precio unitario (S/)","Importe (S/)","Cuartos de pecho","Cuartos de pierna"],
      ...p.lines.map(l=>[l.item_name,stockMeasure(l.item_name,l.unit,l).unit,stockInputValue(l.item_name,l.unit,l.qty,l),
        l.unit,(l.unit_cents/100).toFixed(2),(l.total_cents/100).toFixed(2),l.chicken_breast??"",l.chicken_leg??""]),
      ["Total (S/)","","","","",(p.total_cents/100).toFixed(2)]
    ];
    exportCsv(p.code+".csv",sheet);
  }

  function printPurchases(day, purchases, code=purchaseLotCode(day)) {
    const wholeLot=code===purchaseLotCode(day);
    const total=purchases.reduce((sum,p)=>sum+p.total_cents,0);
    const orders=purchases.map(p=>`<section class="purchase-print-order">
      ${wholeLot?`<h2>Hoja ${e(p.code)}</h2>`:""}
      <p>${e(p.supplier||"Proveedor por definir")} · ${e(p.status)} · Revisión ${e(p.version)}</p>
      ${table(["Insumo","Cantidad","Precio unitario","Importe"],p.lines.map(l=>[
        e(l.item_name),e(purchaseQuantity(l)),e(money(l.unit_cents)+" / "+l.unit),e(money(l.total_cents)),
      ]),"Esta hoja no contiene insumos.")}
      ${purchaseReplacementSummary(p)}
      ${purchases.length>1?`<p class="purchase-print-total">Subtotal <strong>${e(money(p.total_cents))}</strong></p>`:""}
    </section>`).join("");
    printDocument(code,`<header class="purchase-print-heading">
      <p>Juniors · Pollos y parrillas</p>
      <h1>${wholeLot?"Lote de compras":"Hoja de compra"} ${e(code)}</h1>
      <p>${wholeLot?"":`Lote ${e(purchaseLotCode(day))} · `}${e(date(day))}</p>
    </header>${orders}<p class="purchase-print-total purchase-print-grand">Total <strong>${e(money(total))}</strong></p>`);
  }

  function printDocument(code,html){
    const output=document.createElement("section");
    output.id="purchase-print";
    output.innerHTML=html;
    const oldTitle=document.title;
    document.body.append(output);
    document.body.classList.add("printing-purchase");
    document.title=code;
    window.addEventListener("afterprint",()=>{
      output.remove();
      document.body.classList.remove("printing-purchase");
      document.title=oldTitle;
    },{once:true});
    window.print();
  }

  function confirmPurchase(purchase) {
    modal("Confirmar compra · "+purchase.code,
      note(`Se comprometerán ${money(purchase.total_cents)}. En Recepción aparecerán los insumos de ${purchase.supplier}.`)+
      purchaseReplacementSummary(purchase),
      async ()=>{
        await run("gestion.dispatch",{id:purchase.id,version:purchase.version},"Compra confirmada · recepción pendiente");
        receiptLot=purchaseDayOf(purchase);
        go("recepcion");
      },"Confirmar compra");
  }

  function sendPurchaseList(day,purchases) {
    const list=table(["Orden","Proveedor","Insumos","Total"],purchases.map(p=>[
      e(p.code),e(p.supplier||"Por definir"),e(p.lines.length),e(money(p.total_cents))
    ]));
    modal("Enviar lista de pedidos · "+purchaseLotCode(day),list+
      note("Confirma el envío del lote a Recepción. Puedes editarlo hasta las 00:00 de Lima."),
      async()=>{
        await run("gestion.send_purchase_list",{day,orders:purchases.map(({id,version})=>({id,version}))},"Lista de pedidos enviada");
        receiptLot=day;
        go("recepcion");
      },"Enviar lista de pedidos");
  }

  function purchaseActions(p) {
    const draft=p.status==="Borrador";
    const info=button("Detalle",()=>purchaseDetails(p))+purchaseWhatsApp(p);
    if(purchaseDayOf(p)!==(S.calendar_today||S.today))return info;
    const edit=draft||p.status==="Enviada"||p.status==="Recibida"?button("Editar",()=>purchaseForm(p)):"";
    const approval=approve=>confirmAction((approve?"Aprobar ":"Rechazar ")+p.code,
      (p.supplier||"Compra")+" · "+money(p.total_cents),"decide",{id:p.id,version:p.version,approve},
      approve?"Aprobar":"Rechazar","Compra evaluada");
    if (!admin()) return actions(info,edit);
    if (draft) return actions(info,edit,button("Aprobar",()=>approval(true)),button("Rechazar",()=>approval(false)));
    if (p.status==="Aprobada") return actions(info,button("Volver a borrador",()=>confirmAction("Revisar "+p.code,
      "Podrás corregir la cotización y aprobarla de nuevo antes de cursar la compra.",
      "reopen",{id:p.id,version:p.version},"Volver a borrador","Hoja de compra abierta para revisión")),
      button("Confirmar compra",()=>confirmPurchase(p),"primary"));
    const supplement=["Enviada","Recibida"].includes(p.status)?
      button("Agregar insumos",()=>purchaseForm(null,{source:p})):"";
    return actions(info,edit,supplement);
  }

  function budgetCard(b) {
    return panel("Presupuesto de compras",stack(
      group(metric("Disponible",money(b.available_cents)), metric("Ventas netas",money(b.sales_cents)),
        metric("Compras recibidas",money(b.spent_cents)),metric("Comprometido",money(b.committed_cents)),
        metric("Otros gastos de caja",money(b.other_expenses_cents))),
      note("Disponible = fondo inicial + ventas netas − compras recibidas − compromisos − otros gastos de caja.")),
      button("Editar fondo",()=>modal("Fondo inicial",
        input("soles","Fondo de apertura (S/)","number",b.opening_cents/100,numberAttrs+" required")+
        note("Se reemplazará el fondo de apertura utilizado para calcular el saldo."),
        v=>run("gestion.fund",{opening_cents:cents(v.soles)},"Fondo actualizado"))));
  }

  const reportSummary = r => {
    const items=table(["Insumo","Disponible","Mínimo","Compra sugerida"],r.lines.map(l=>[
      e(l.item_name),e(qtyText(l,l.available)),e(qtyText(l,l.minimum)),e(qtyText(l,l.suggested))
    ]),"Todos los insumos superaban el mínimo en el momento del informe.");
    const sent=r.sent_purchases||[];
    modal("Faltantes · "+r.code,'<div class="full">'+note(when(r.created)+" · Hora de Lima")+
      items+(sent.length?note("Compras enviadas · "+sent.join(", ")):"")+'</div>',
      r.lines.length&&!sent.length?()=>previewShortage(r):null,"Enviar lista de compras");
  };

  async function previewShortage(r){
    const plan=await api("gestion.preview_shortage_purchase",{id:r.id});
    const canSend=plan.lines.some(l=>l.qty_m);
    const lines=plan.lines.map(l=>[
      e(l.item_name),e(l.display_unit_milli&&l.needed_m%l.display_unit_milli?`${fmt(l.needed_m/1000)} ${l.unit}`:qtyText(l,l.needed_m/1000)),
      e(qtyText(l,l.qty_m/1000)),
      l.supplier?e(l.supplier)+sub(l.source):muted(l.needed_m?"Sin cotización":"Cubierto"),
      l.qty_m?e(money(l.total_cents)):muted("—")
    ]);
    modal("Enviar lista de compras · "+r.code,`<div class="full">${note(purchaseLotCode(plan.day)+" · "+date(plan.day))}
      ${note(`Saldo ${money(plan.available_cents)} · Total de compra ${money(plan.total_cents)} · Quedará ${money(plan.available_cents-plan.total_cents)}`)}
      ${table(["Insumo","Pendiente de cubrir","A comprar","Proveedor","Importe"],lines)}
      ${note(canSend?"Si el saldo es insuficiente, se procura cubrir la misma proporción de cada faltante y se redistribuye el saldo según las cantidades que se puedan comprar.":
        "No hay cantidades para enviar con las cotizaciones, el saldo y las existencias actuales.")}</div>`,
      canSend?async()=>{
        const result=await run("gestion.send_shortage_purchase",{id:r.id,signature:plan.signature},"Lista de compras enviada a Recepción");
        receiptLot=result.day;
        go("recepcion");
      }:null,"Enviar a Recepción");
  }

  pages.compras = () => {
    const purchases=rows("purchases");
    const today=S.calendar_today||S.today;
    const days=[...new Set([today,...purchases.map(purchaseDayOf)])].sort().reverse();
    const day=days.includes(selectedPurchaseDay)?selectedPurchaseDay:today;
    const lot=purchases.filter(p=>purchaseDayOf(p)===day);
    const pending=lot.filter(p=>["Borrador","Aprobada"].includes(p.status));
    const period=`<div class="actions filters">${select("purchase_day","Lote diario",days.map(d=>[
      d,date(d)+" · "+purchaseLotCode(d),
    ]),day)}${lot.length?button("Exportar lote en PDF",()=>printPurchases(day,lot)):""}
      ${admin()&&day===today&&pending.length?button("Enviar lista de pedidos",()=>sendPurchaseList(day,pending),"primary"):""}</div>`;
    const procurement=panel(admin()?"Hojas de compra":"Hojas de compra delegadas",
      period+table(["Orden","Proveedor","Responsable","Total","Estado",""],lot.map(p=>[
        e(p.code)+sub(when(p.created)),e(p.supplier||"Por definir")+sub(p.origin),e(p.assignee||"Administración"),
        e(money(p.total_cents)),badge(p.status),purchaseActions(p)
      ]),"Este lote todavía no tiene hojas de compra."),admin()?button("Proveedores",suppliers)+
        (day===today?button("Nueva compra",()=>purchaseForm(null,{day}),"primary"):""):"");
    if (!admin()) return procurement;
    const reports=panel("Informes de faltantes",
      '<p class="muted">Conteo diario a las '+e(S.schedule)+' (Lima), mientras la aplicación esté en ejecución.</p>'+
      table(["Informe","Generación","Insumos críticos","Compra asociada",""],rows("reports").map(r=>[
        e(r.code)+sub(when(r.created)),e(r.scheduled?"Programada":"Manual"),e(r.count),e(r.purchase_id?label("OC",r.purchase_id):"—"),
        button("Ver faltantes",()=>reportSummary(r))
      ]),"El primer conteo aparecerá a la hora programada o al generar un informe."),
      actions(button("Cambiar hora",()=>modal("Horario del informe",
        input("time","Hora de Lima","time",S.schedule,"required"),
        v=>run("gestion.schedule",{time:v.time},"Horario guardado"))),
        button("Generar informe",()=>confirmAction("Generar informe de faltantes",
          "Se guardará el conteo actual. Si hay insumos críticos, se creará una hoja de compra editable.",
          "report",{},"Generar informe","Informe generado"))));
    return stack(budgetCard(S.budget),procurement,reports);
  };
  document.addEventListener("change",event=>{
    if(route==="recepcion"&&event.target.name==="receipt_lot"){
      receiptLot=event.target.value;
      render();
      document.querySelector('#view [name="receipt_lot"]')?.focus();
    }
    if(route==="compras"&&event.target.name==="purchase_day"){
      selectedPurchaseDay=event.target.value===(S.calendar_today||S.today)?"":event.target.value;
      render();
      document.querySelector('#view [name="purchase_day"]')?.focus();
    }
  });

  function configureAlerts() {
    const fields=select("item_id","Insumo",itemOptions())+
      input("min_qty","Cantidad mínima crítica","number","","required min=0 max=1000000 step=0.001")+
      '<div id="alert-expiry-fields">'+
      input("warn_days","Avisar antes del vencimiento (días)","number","","required min=0 max=3650 step=1")+
      '</div><p id="alert-expiry-preview" class="muted" aria-live="polite"></p>';
    const dialog=modal("Configurar alertas",fields,values=>{
      const selected=item(Number(values.item_id));
      values.min_qty=stockQuantityPayload(selected.name,selected.unit,values.min_qty,selected,selected.min_qty);
      return run("gestion.configure_alerts",values,"Alertas del insumo actualizadas");
    },"Guardar alertas");
    const form=dialog.querySelector("form");
    const itemField=form.elements.namedItem("item_id");
    const minimum=form.elements.namedItem("min_qty");
    const days=form.elements.namedItem("warn_days");
    const expiryFields=dialog.querySelector("#alert-expiry-fields");
    const preview=dialog.querySelector("#alert-expiry-preview");

    function updatePreview() {
      const selected=item(Number(itemField.value));
      const source=item(selected.base_id)||selected;
      if(!source.perishable){
        preview.textContent="Este insumo se registra sin vencimiento.";
        return;
      }
      const lot=rows("lots").find(l=>l.item_id===source.id&&l.expiry&&l.expiry>=(S.calendar_today||S.today));
      const shared=source.id!==selected.id?`Se usan los lotes de ${source.name}. `:"";
      if(!lot){
        preview.textContent=shared+"El aviso se aplicará cuando ingresen lotes con fecha de vencimiento.";
        return;
      }
      const expiryText=`Próximo vencimiento: ${date(lot.expiry)} (${lot.code}).`;
      if(!days.value||!days.validity.valid){
        preview.textContent=shared+expiryText;
        return;
      }
      const alertDate=new Date(lot.expiry+"T00:00:00Z");
      alertDate.setUTCDate(alertDate.getUTCDate()-Number(days.value));
      preview.textContent=shared+expiryText+` Aviso desde el ${date(alertDate.toISOString())}.`;
    }

    function loadSettings() {
      const selected=item(Number(itemField.value));
      const source=item(selected.base_id)||selected;
      minimum.value=stockInputValue(selected.name,selected.unit,selected.min_qty,selected);
      setItemQuantityStep(minimum,selected.name,true,minimum.value,selected);
      minimum.max=stockInputValue(selected.name,selected.unit,1000000,selected);
      minimum.closest("label").querySelector("span").textContent=
        `Cantidad mínima crítica (${stockMeasure(selected.name,selected.unit,selected).unit})`;
      days.value=source.warn_days;
      days.disabled=!source.perishable;
      expiryFields.hidden=days.disabled;
      updatePreview();
    }
    itemField.addEventListener("change",loadSettings);
    minimum.addEventListener("input",()=>{
      const selected=item(Number(itemField.value));
      setItemQuantityStep(minimum,selected.name,true,stockInputValue(selected.name,selected.unit,selected.min_qty,selected),selected);
    });
    days.addEventListener("input",updatePreview);
    loadSettings();
  }

  pages.alertas = () => {
    const data=rows("alerts"), active=data.filter(x=>!x.closed);
    return stack(group(metric("Alertas activas",active.length),
      metric("En stock mínimo",active.filter(x=>x.kind==="Stock mínimo").length),
      metric("Próximos a vencer",active.filter(x=>x.kind==="Próximo a vencer").length)),
      panel("Seguimiento de alertas",table(["Alerta","Insumo","Detalle","Fecha","Estado"],data.map(x=>[
        e(x.code),e(x.item_name)+sub(x.area),e(x.message),e(when(x.created)),
        badge(x.closed?"Resuelta":"Activa")+(x.closed?sub(when(x.closed)):"")
      ]),"No se han detectado alertas en tu inventario."),
      admin()&&rows("items").length?button("Configurar alertas",configureAlerts,"primary"):""));
  };
})();
