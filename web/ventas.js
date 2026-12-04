
"use strict";

// Importes en céntimos. Los cobros y devoluciones pertenecen al día de su propia operación.
function ventasPeriodo(orders,start,end){
 const report={count:0,gross:0,refunded:0,voided:0,net:0,unlocated:0,entries:[],collections:new Map()};
 const rows=new Map();
 const deliveries=new Map();
 function addLine(line,quantity,cents,isReturn){
   let row=rows.get(line.product_id);
   if(!row){row={name:line.name,sold:0,returned:0,amount:0};rows.set(line.product_id,row)}
   if(isReturn){row.returned+=quantity;row.amount-=cents}else{row.sold+=quantity;row.amount+=cents}
 }
 const inRange=at=>at&&at.slice(0,10)>=start&&at.slice(0,10)<=end;
 for(const o of orders){
   const driver=o.delivery_driver;
   const fee=o.delivery_cents||0;
   const reference=orderReference(o);
   const delivery=deliveries.get(driver)||{orders:0,collected:0,returned:0};
   if(driver)deliveries.set(driver,delivery);
   const v=o.sale_void;
   if(v&&inRange(v.cash_day)){
     report.voided+=v.cents;
     report.entries.push({at:v.at,kind:"Anulación de venta",code:o.sale_code||o.code,order:o.code,day:o.day,mesa:reference,who:v.actor,amount:-v.cents,id:o.id});
     delivery.returned+=o.delivery_remaining_cents||0;
     if(o.paid_at)for(const l of o.lines)addLine(l,-(l.qty-l.refunded),-Math.round(l.price*100)*(l.qty-l.refunded),false);
   }
   if(!o.paid_at)continue;
   const credits=new Map();
   if(inRange(o.cash_day||o.paid_at)){
     let gross=fee;
     delivery.orders++;
     delivery.collected+=fee;
     for(const line of o.lines){
       const amount=Math.round(line.price*100)*line.qty;
       gross+=amount;addLine(line,line.qty,amount,false);
     }
     report.gross+=gross;report.count++;
     const payments=o.payments?.length?o.payments:[{method:o.payment_method||"Sin especificar",cents:gross}];
     for(const {method,cents} of payments){
       report.collections.set(method,(report.collections.get(method)||0)+cents);
     }
     report.entries.push({at:o.paid_at,kind:"Cobro",payments,code:o.sale_code,order:o.code,day:o.day,mesa:reference,who:o.cashier,amount:gross,id:o.id});
   }
   for(const r of o.returns||[]){
     const line=o.lines.find(l=>l.product_id===r.product_id);
     if(!line)continue;
     const productAmount=Math.round(line.price*100)*r.qty;
     const deliveryAmount=r.delivery_cents||0;
     const amount=productAmount+deliveryAmount;
     if(r.undone_at&&inRange(r.undone_day)){
       report.refunded-=amount;addLine(line,-r.qty,-productAmount,true);
       delivery.returned-=deliveryAmount;
       report.entries.push({at:r.undone_at,kind:"Reversión de devolución",code:r.code,order:o.code,day:o.day,mesa:reference,who:r.undone_by,amount,id:o.id});
     }
     if(!r.undone_at)credits.set(line.product_id,(credits.get(line.product_id)||0)+r.qty);
     if(!inRange(r.cash_day||r.at))continue;
     report.refunded+=amount;addLine(line,r.qty,productAmount,true);
     delivery.returned+=deliveryAmount;
     report.entries.push({at:r.at,kind:"Devolución",code:r.code,order:o.code,day:o.day,mesa:reference,who:r.operator,amount:-amount,id:o.id});
   }
   for(const l of o.lines){
     report.unlocated+=Math.max(0,l.refunded-(credits.get(l.product_id)||0))*Math.round(l.price*100);
   }
 }
 report.net=report.gross-report.refunded-report.voided;
 report.deliveries=[...deliveries].filter(([,d])=>d.orders||d.returned).sort(([a],[b])=>a.localeCompare(b,"es"));
 report.products=[...rows.values()].sort((a,b)=>b.amount-a.amount||a.name.localeCompare(b.name,"es"));
 report.entries.sort((a,b)=>b.at.localeCompare(a.at)||b.id-a.id||a.kind.localeCompare(b.kind));
 return report;
}
(() => {
 let owner=null,from="",to="",draftFrom="",draftTo="",activeDay="",customPeriod=false;
 const money=cents=>cash(cents/100);
 const resultLabel=value=>value<0?"Pérdida":value>0?"Ganancia":"Resultado";
 const expensesFor=(start,end)=>(S.cash_expenses||[]).filter(e=>e.day>=start&&e.day<=end);
 const wasteExpensesFor=(start,end)=>(S.waste_expenses||[]).filter(e=>e.day>=start&&e.day<=end);
 const lossCost=entries=>entries.reduce((sum,e)=>sum+(e.cost_cents??0),0);
 function cashResult(net,expenses){
   const active=expenses.filter(e=>!e.void_at);
   const personal=active.filter(e=>e.kind==="Personal").reduce((sum,e)=>sum+e.cents,0);
   const market=active.filter(e=>e.kind==="Mercado").reduce((sum,e)=>sum+e.cents,0);
   return {personal,market,result:net-personal-market};
 }
 function periodResult(net,start,end){
   const count=cashResult(net,expensesFor(start,end));
   const wastes=wasteExpensesFor(start,end);
   const receiptEvents=S.receipt_losses||[];
   const rejections=receiptEvents.filter(e=>e.day>=start&&e.day<=end);
   const committed=receiptEvents.filter(e=>e.purchase_expense_day>=start&&e.purchase_expense_day<=end)
      .reduce((sum,e)=>sum+e.committed_cents,0);
   const wasteLoss=lossCost(wastes),receiptLoss=lossCost(rejections);
   const supplierRefunds=-lossCost(rejections.filter(e=>e.refund));
   const losses=wasteLoss+receiptLoss;
   return {...count,wastes,rejections,wasteLoss,receiptLoss,losses,committed,supplierRefunds,
     adjusted:count.result+committed-losses};
 }
 async function openCashCount(start,end){
   await reload();
   const sales=ventasPeriodo(S.orders,start,end);
   const count=periodResult(sales.net,start,end);
   const amounts=[
     ["Ventas cobradas",sales.gross],["Devoluciones",-sales.refunded],["Anulaciones",-sales.voided],
     ["Ventas netas",sales.net],["Gastos de personal",-count.personal],["Gastos de mercado",-count.market],
     ...(count.supplierRefunds?[["Reembolsos de proveedores recibidos",count.supplierRefunds]]:[]),
     ["Saldo de caja",count.result+count.supplierRefunds],
     ...(count.committed?[["Rechazos ya incluidos en mercado",count.committed]]:[]),
     ["Mermas aprobadas",-count.wasteLoss],["Rechazos de recepción antes de reembolsos",-(count.receiptLoss+count.supplierRefunds)],
   ];
   const period=start===end?displayDate(start):displayDate(start)+" al "+displayDate(end);
   modal("Arqueo de caja",`<p>${h(period)}</p>${table(["Concepto","Importe"],amounts.map(([label,value])=>[h(label),money(value)]))}
     <div class="total"><strong>${resultLabel(count.adjusted)} después de pérdidas</strong><strong>${money(count.adjusted)}</strong></div>
     <p class="muted">Pérdidas del período ${money(count.losses)}. ${count.wastes.filter(e=>e.cost_cents==null).length} mermas sin costo registrado.</p>`,null);
 }
 function setWasteCost(expense){
   modal("Registrar costo de "+expense.code,
     `<p>${h(expense.item_name)} · ${h(expense.reason)}</p>`+
     input("amount","Costo total de la merma (S/)","number","",'min="0" step="0.01" required'),
     v=>run("gestion.waste_cost",{id:expense.id,cost_cents:Math.round(Number(v.amount)*100)},"Costo de merma registrado"));
 }
 function addExpense(){
   modal("Registrar gasto",input("day","Jornada","date",S.today,"readonly required")+
     input("receipt_preview","Boleta provisional","text",S.next_cash_expense_code,"readonly")+
     select("kind","Tipo",[["Personal","Personal"],["Mercado","Mercado"]])+
     input("reference","Referencia externa (opcional)","text","","maxlength=100")+
     input("concept","Concepto","text","","required maxlength=300")+
     input("amount","Importe (S/)","number","","min=0.01 step=0.01 required"),
     async ({day,kind,reference,concept,amount})=>{
       const expense=await run("gestion.cash_expense",{day,kind,reference,concept,amount},"");
       toast("Gasto registrado · "+expense.code);
     });
 }
 function downloadReport(report){
   const rows=[["Fecha y hora","Operación","Código","Comanda","Jornada de comanda","Mesa o referencia","Responsable","Importe (S/)","Medios de pago"]];
   for(const e of report.entries)rows.push([e.at,e.kind,e.code,e.order,e.day,e.mesa,e.who,e.amount/100,formatPayments(e.payments)]);
   exportCsv(`Ventas_${from}_${to}.csv`,rows);
 }
 function viewDay(day){
   owner=S.user.id;activeDay=S.today;
   selectPeriod(day,day);
   go("ventas");
 }
 function selectPeriod(start,end,custom=true){
   from=draftFrom=start;
   to=draftTo=end;
   customPeriod=custom;
 }
 function shiftPeriod(days){
   const shift=iso=>{
     const date=new Date(iso+"T00:00:00Z");
     date.setUTCDate(date.getUTCDate()+days);
     return date.toISOString().slice(0,10);
   };
   selectPeriod(shift(from),shift(to));
   render();
 }
 function openDay(day){
   const expected=S.today;
   modal("Abrir jornada",input("day","Fecha de trabajo","date",day||S.today,"required")+
     "<p>La fecha seleccionada se aplicará a Atención, preparación y Caja.</p>",
     v=>run("gestion.cash_day",{day:v.day,expected_day:expected},"Jornada abierta"),"Abrir jornada");
 }
 pages.jornadas=()=>{
   const counts=new Map();
   for(const order of S.orders)counts.set(order.day,(counts.get(order.day)||0)+1);
   const rows=S.registered_days.map(d=>[
     h(d.day),d.day===S.today?badge("Activa"):"",
     counts.get(d.day)||0,h(d.opened_by||"—"),h(d.opened_at||"—"),
     button("Ver comandas",()=>viewOrdersDay(d.day),"link")+button("Ver arqueo",()=>viewDay(d.day),"link")+(d.day===S.today?"":button("Abrir jornada",()=>openDay(d.day),"secondary"))]);
   return panel("Jornada activa · "+displayDate(S.today),table(["Fecha","Estado","Comandas","Registrada por","Fecha de registro","Acciones"],rows),
     button("Abrir fecha",()=>openDay(),"primary"));
 };
 function saleActions(o){
   if(!o)return "";
   if(o.cancel_request)return '<small class="muted">Anulación solicitada</small>';
   const refund=o.status==="Cobrado"&&o.details.some(d=>d.refundable_qty>0)?
     button("Gestionar devolución",()=>refundOrder(o),"secondary"):"";
   return refund+(canRequestCancel(o)?button("Solicitar anulación",()=>requestCancel(o),"secondary"):"");
 }
 function collectionPanel(){
   const orders=S.orders.filter(o=>o.day===S.today&&["Reservado","Por revisar"].includes(o.status)&&!o.cancel_request&&o.details.some(d=>d.status==="Entregado"));
   const rows=orders.map(o=>{
     const cents=chargeableCents(o);
     return [h(o.code),h(orderReference(o)),cash(o.total),money(cents),
       button("Cobrar",()=>chargeOrder(o),"primary")+button("Solicitar anulación",()=>requestCancel(o),"secondary")];
   });
   return panel("Comandas con entregas · "+displayDate(S.today),table(["Comanda","Mesa o delivery","Solicitado","A cobrar ahora","Acción"],rows,"Aún no hay comandas pendientes de cobro con productos entregados."));
 }
 function paint(){
   if(!["admin","caja"].includes(S.user.role))return "";
   if(owner!==S.user.id){owner=S.user.id;selectPeriod(S.today,S.today,false)}
   else if(!customPeriod&&activeDay!==S.today)selectPeriod(S.today,S.today,false);
   activeDay=S.today;
   const r=ventasPeriodo(S.orders,from,to);
   const metric=(label,value)=>`<div class="metric"><span>${h(label)}</span><b class="value">${h(value)}</b></div>`;
   const records=r.entries.map(e=>[
      `<b>${h(e.code)}</b><small class="sub">${h(e.kind)}</small>${e.payments?.length?`<small class="sub">${h(formatPayments(e.payments))}</small>`:""}`,
      h(e.at),`<b>${h(e.order)}</b><small class="sub">${h(displayDate(e.day))}</small>`,
      h(e.mesa),h(e.who),money(e.amount),button("Ver detalle de comanda",()=>details(S.orders.find(o=>o.id===e.id),true),"link")+(e.kind==="Cobro"?saleActions(S.orders.find(o=>o.id===e.id)):"")]);
   const products=r.products.map(p=>[h(p.name),fmt(p.sold),fmt(p.returned),money(p.amount)]);
   const filters=`<form id="ventas-filtro" class="actions filters">${input("desde","Desde","date",draftFrom,"required")}${input("hasta","Hasta","date",draftTo,"required")}<button class="btn primary">Consultar</button></form>`+
     `<div class="actions">${button("Día anterior",()=>shiftPeriod(-1),"secondary")}${button("Día siguiente",()=>shiftPeriod(1),"secondary")}${button("Hoy",()=>viewDay(S.calendar_today||S.today),"secondary")}${button("Jornada activa",()=>viewDay(S.today),"secondary")}</div>`;
   const expenses=expensesFor(from,to);
   const count=periodResult(r.net,from,to);
   const lossRows=[
     ...count.wastes.map(e=>({...e,type:"Merma aprobada",reference:e.lot_id?"LT"+String(e.lot_id).padStart(4,"0"):"—"})),
     ...count.rejections.map(e=>({...e,type:e.refund?"Reembolso de proveedor":e.reversal?"Reversión de rechazo":"Rechazo de recepción",reference:e.supplier})),
   ].sort((a,b)=>b.day.localeCompare(a.day)).map(e=>[
     h(displayDate(e.day)),h(e.type),h(e.code),h(e.item_name),h(e.reference),h(e.reason),
     e.cost_cents==null?"Sin costo registrado":money(e.cost_cents),
     e.cost_cents==null&&S.user.role==="admin"?button("Registrar costo",()=>setWasteCost(e),"link"):h(e.reviewer),
   ]);
   const outsidePurchase=(S.cash_expenses||[]).find(e=>e.purchase_id&&!e.void_at&&(e.day<from||e.day>to));
   const purchaseNotice=outsidePurchase?`<div class="notice actions">
     <span>Hay compras registradas el ${h(displayDate(outsidePurchase.day))} fuera del período de caja.</span>
     ${button("Incluir esas compras en el arqueo",()=>{
       selectPeriod(outsidePurchase.day<from?outsidePurchase.day:from,outsidePurchase.day>to?outsidePurchase.day:to);
       render();
     },"link")}</div>`:"";
   const expenseRows=expenses.map(e=>[h(displayDate(e.day)),h(e.code),h(e.kind),h(e.purchase_id?"OC"+String(e.purchase_id).padStart(4,"0"):e.reference||"—"),h(e.concept),money(e.cents),h(e.actor),
     e.void_at?h("Anulado · "+e.void_reason+" · "+e.void_by):e.purchase_id?"Automático · Compras":e.day!==S.today?"Registrado":button("Anular",()=>modal("Anular gasto · "+e.code,input("reason","Motivo","text","","required"),
       v=>run("gestion.void_expense",{id:e.id,day:e.day,reason:v.reason},"Gasto anulado")),"link")]);
   const methodOrder=new Set([...paymentMethods,"Sin especificar","Cambio",...r.collections.keys()]);
   const methods=[...methodOrder].map(method=>[method,r.collections.get(method)]).filter(([,amount])=>amount);
   const expectedDay=S.today;
   const jornada=button("Cambiar jornada",()=>modal("Jornada de caja",input("day","Fecha de trabajo (vacía para usar la fecha actual)","date",S.today),
     async v=>{await run("gestion.cash_day",{...v,expected_day:expectedDay},"Jornada actualizada");selectPeriod(S.today,S.today,false);render()}),"secondary");
   return collectionPanel()+panel("Período de caja",filters,jornada)+`<div class="metrics">${metric("Ventas cobradas",r.count)}${metric("Cobros",money(r.gross))}${metric("Devoluciones",money(r.refunded))}${metric("Anulaciones",money(r.voided))}${metric("Ingreso neto",money(r.net))}</div>`+
      (r.unlocated?`<p class="notice">El historial anterior contiene ${money(r.unlocated)} en devoluciones sin fecha registrada. El informe incluye los movimientos con fecha verificable.</p>`:"")+
      panel("Arqueo de caja",`<div class="metrics">${metric("Ventas netas",money(r.net))}${metric("Personal",money(count.personal))}${metric("Mercado",money(count.market))}${count.supplierRefunds?metric("Reembolsos de proveedores",money(count.supplierRefunds)):""}${metric("Saldo de caja",money(count.result+count.supplierRefunds))}${metric("Pérdidas netas de inventario",money(count.losses))}${metric(resultLabel(count.adjusted)+" después de pérdidas",money(count.adjusted))}</div>`+
        table(["Medio de pago","Cobros"],methods.map(([m,v])=>[h(m),money(v)]),"Sin cobros"),
        button("Calcular arqueo",()=>openCashCount(from,to),"primary"))+
      panel("Gastos de caja",purchaseNotice+table(["Fecha","Boleta","Tipo","Referencia","Concepto","Importe","Responsable","Estado"],expenseRows,"Sin gastos en el período seleccionado."),button("Registrar gasto",addExpense,"primary"))+
      panel("Pérdidas de inventario",`<div class="metrics">${metric("Mermas aprobadas",money(count.wasteLoss))}${metric("Rechazos de recepción (neto)",money(count.receiptLoss))}${metric("Pérdida neta",money(count.losses))}</div>`+
        table(["Fecha","Tipo","Documento","Insumo","Lote o proveedor","Motivo","Importe","Responsable"],lossRows,"Sin pérdidas registradas en el período seleccionado."))+
      panel("Movimientos de caja",table(["Documento","Fecha de operación","Comanda","Mesa o referencia","Responsable","Importe","Acción"],records,"Sin cobros ni devoluciones en este período."),
            records.length?button("Descargar CSV",()=>downloadReport(r)):"")+
      (r.deliveries.length?panel("Delivery por motorizado",table(["Motorizado","Pedidos cobrados","Envíos cobrados","Ajustes de envíos","Total neto"],
        r.deliveries.map(([driver,d])=>[h(driver),d.orders,money(d.collected),money(-d.returned),money(d.collected-d.returned)]))):"")+
      panel("Ventas por producto",table(["Producto","Unidades cobradas","Devueltas","Importe neto"],products,"Sin productos en el período seleccionado."));
 }
 pages.ventas=paint;
 document.addEventListener("input",e=>{
   const field=e.target,form=field.form;
   if(form?.id!=="ventas-filtro")return;
   if(field.name==="desde")draftFrom=field.value;
   if(field.name==="hasta")draftTo=field.value;
   if(draftFrom&&draftTo&&draftFrom>draftTo){
     if(field.name==="desde")form.elements.hasta.value=draftTo=draftFrom;
     else if(field.name==="hasta")form.elements.desde.value=draftFrom=draftTo;
   }
   customPeriod=true;
 });
 document.addEventListener("submit",e=>{
   if(e.target.id!=="ventas-filtro")return;e.preventDefault();
   const form=e.target,values=new FormData(form),a=values.get("desde"),b=values.get("hasta");
   if(!a||!b)return;
   if(a>b){toast("La fecha inicial debe ser anterior o igual a la fecha final.",true);return}
   selectPeriod(a,b);
   render();
 });
})();

