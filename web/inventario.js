/* Existencias y movimientos comparten los controles de formularios de la aplicación. */
(() => {
  let tab = 'stock', detail = null, selectedItem = '', area = '', category = '';
  let moves = null, historyFilter = {}, owner = null;
  const isAdmin = () => S.user.role === 'admin';
  const itemById = id => S.items.find(item => Number(item.id) === Number(id));
  const asOptions = names => names.map(value => [value, value]);
  const itemOptions = list => list.map(i => [i.id, `${i.code} · ${i.name} (${stockMeasure(i.name,i.unit,i).unit})`]);
  const option = (value, label, selected) => `<option value="${h(String(value))}" ${String(value) === String(selected) ? 'selected' : ''}>${h(label)}</option>`;
  const metric = (value, label) => `<div class="metric"><div class="value">${h(String(value))}</div><span class="muted">${h(label)}</span></div>`;
  const yesNo = [[0,'No'],[1,'Sí']];
  const stockQuantity=(item,value)=>formatStockQuantity(item.name,item.unit,value,item);
  const quantityLabel=(field,label)=>{field.closest('label').querySelector('span').textContent=label;};
  const canUseManualBarStock=()=>isAdmin()||S.user.role==='area'&&S.inventory_access_areas.includes('Barra');
  const inventoryCategories=()=>S.item_categories??
    [...new Set(S.items.map(i=>i.category).filter(Boolean))].sort((a,b)=>a.localeCompare(b,'es'));

  function resetForUser() {
    const access = JSON.stringify([S.user.id, S.user.role, S.user.area]);
    if (owner === access) return;
    owner = access;
    tab = 'stock'; detail = null; moves = null; historyFilter = {};
    selectedItem = ''; area = ''; category = '';
  }
  function showTab(next) {
    tab = next; detail = null; refreshPanel();
  }
  function refreshPanel() {
    const slot = document.getElementById('inventory-module');
    if (slot) {
      slot.innerHTML = inventoryPanel();
      prune();
    }
  }
  function sharedAreaNotice(item) {
    const baseId=item.base_id||item.id;
    const sharesStock=baseId!=null&&S.items.some(other=>other.base_id===baseId);
    return sharesStock?'<p class="muted">El cambio de área se aplica también a las presentaciones que comparten este stock.</p>':'';
  }
  function itemAreaField(selected) {
    return `<label class="field"><span>Área responsable</span><select name="area" required>
      ${option('','Seleccionar área',selected||'')}${S.areas.map(name=>option(name,name,selected)).join('')}
    </select></label>`;
  }
  function formItem(i = {}) {
    const suggested=i.code||S.next_item_code;
    const rule=S.rules.find(r=>Number(r.source_id)===Number(i.id));
    const ruleTarget=itemById(rule?.target_id);
    const targets=itemOptions(S.items.filter(item=>Number(item.id)!==Number(i.id)));
    const cuts=(i.base_id?itemById(i.base_id):i)?.chicken_parts;
    const withPresentation=values=>{
      const size=Math.round(Number(values.base_per_unit)*1000);
      const name=values.display_unit.trim();
      const usePresentation=name&&size>0&&!(potatoStep(values.name,values.unit)&&name.toLowerCase()===values.unit.trim().toLowerCase());
      return {...i,name:values.name,unit:values.unit,display_unit:usePresentation?name:null,display_unit_milli:usePresentation?size:null};
    };
    const fields = input('code','Código del insumo','text',suggested||'','maxlength="32"') +
      input('name','Nombre del insumo','text',i.name || '','required maxlength="100"') +
      select('category','Categoría',[['','Sin categoría'],...asOptions(inventoryCategories())],i.category||'') +
      itemAreaField(i.area) + sharedAreaNotice(i) +
      input('unit','Unidad de referencia','text',i.unit || '','required maxlength="20" placeholder="kg, L, und…"') +
      input('display_unit','Presentación de trabajo (opcional)','text',i.display_unit||'','maxlength="20" placeholder="Botella, filete, porción…"') +
      input('base_per_unit','Cantidad por presentación','number',i.display_unit_milli?i.display_unit_milli/1000:'','min="0.001" max="1000000" step="0.001"') +
      (cuts?`<div class="field"><span>Subdivisión de pollo cocido</span>
        <small class="sub">Pecho ${fmt(cuts.pecho)} · Pierna ${fmt(cuts.pierna)} cuartos disponibles</small>
        ${button('Ver y separar cortes por lote',()=>{document.querySelector('#dialog').close();openItem(i)},'secondary')}
        ${button('Registrar entrada por cortes',()=>formChickenEntry(itemById(i.base_id)||i),'secondary')}</div>`:'') +
      select('weighing','Registro de peso',[['unweighed','Sin pesar'],['weighed','Con peso']],i.default_piece_grams?'weighed':'unweighed') +
      '<div data-item-weight hidden>' + input('default_piece_grams','Peso habitual por unidad (g)','number',i.default_piece_grams??'',
        'min="1" max="1000000" step="1"') + '<small class="sub">Es una referencia. Puedes indicar otro peso al comprar o clasificar las piezas del lote.</small></div>' +
      input('min_qty','Cantidad mínima','number',stockInputValue(i.name,i.unit,i.min_qty ?? 0,i),'required min="0"') +
      input('warn_days','Avisar días antes de vencer','number',i.warn_days ?? 3,'required min="0" max="3650" step="1"') +
      select('perishable','¿Requiere vencimiento?',yesNo,Number(i.perishable ?? 1)) +
      select('transformable','¿Se transforma en otro insumo?',yesNo,Number(i.transformable ?? 0)) +
      select('target_id','Producto resultante de la transformación',[['','Seleccionar insumo resultante'],...targets],rule?.target_id || '') +
      input('source_qty','Cantidad de materia prima por preparación','number',stockInputValue(i.name,i.unit,rule?.source_qty ?? null,i),'required') +
      input('target_qty','Cantidad de producto resultante','number',stockInputValue(ruleTarget?.name,ruleTarget?.unit,rule?.target_qty ?? null,ruleTarget),'required') +
      '<p class="muted">Equivalencia por preparación. Para convertir 1 pollo crudo en 1 pollo cocido, indica 1 y 1.</p>' +
      select('transform_now','Acción al guardar',[[0,'Guardar equivalencia'],[1,'Guardar y transformar ahora']],0) +
      '<div id="inv-transform-now" class="stack" hidden>' +
      input('transform_qty','Número de preparaciones a ejecutar','number',1,'min="1" max="10000" step="1" required') +
      input('transform_expiry','Vencimiento del producto resultante','date','','') +
      '<p id="inv-transform-summary" class="notice" aria-live="polite"></p></div>';
    const dialog=modal(i.id ? `Editar ${i.code}` : 'Nuevo insumo',fields,
      async values=>{
        if(i.id)values.id=i.id;
        const source=withPresentation(values);
        const {display_unit,base_per_unit}=values;
        values.presentation={display_unit,base_per_unit,expected_unit_milli:i.display_unit_milli||0};
        values.min_qty=stockQuantityPayload(values.name,values.unit,values.min_qty,source,i.min_qty);
        if(values.target_id){
          const target=itemById(values.target_id);
          values.source_qty=stockQuantityPayload(values.name,values.unit,values.source_qty,source,Number(values.target_id)===rule?.target_id?rule.source_qty:null);
          values.target_qty=stockQuantityPayload(target.name,target.unit,values.target_qty,target,Number(values.target_id)===rule?.target_id?rule.target_qty:null);
        }
        const saved=await run('inv.item',values,'');
        toast(saved.transformed?'Transformación registrada · materia prima descontada y producto resultante ingresado':'Insumo guardado · '+saved.code);
      });
    const form=dialog.querySelector('form');
    let previousSource=i;
    const update=()=>{
      const values=Object.fromEntries(new FormData(form));
      const equivalence=form.elements.namedItem('base_per_unit');
      const hasPresentation=!!values.display_unit.trim();
      equivalence.disabled=!hasPresentation;
      equivalence.required=hasPresentation;
      equivalence.closest('label').style.display=hasPresentation?'':'none';
      quantityLabel(equivalence,values.unit?`Cantidad por presentación (${values.unit})`:'Cantidad por presentación');
      const source=withPresentation({...values,base_per_unit:equivalence.value});
      const sourceMeasure=stockMeasure(source.name,source.unit,source);
      const previousMeasure=stockMeasure(previousSource.name,previousSource.unit,previousSource);
      if(source.unit===previousSource.unit&&sourceMeasure.factor!==previousMeasure.factor){
        for(const name of ['min_qty','source_qty']){
          const field=form.elements.namedItem(name);
          if(field.value!=='')field.value=Number((Number(field.value)*sourceMeasure.factor/previousMeasure.factor).toFixed(9));
        }
      }
      previousSource=source;
      const weighed=values.weighing==='weighed';
      const weight=form.elements.namedItem('default_piece_grams');
      form.querySelector('[data-item-weight]').hidden=!weighed;
      weight.disabled=!weighed;
      weight.required=weighed;
      const enabled=values.transformable==='1';
      for(const name of ['target_id','transform_now'])form.elements.namedItem(name).disabled=!enabled;
      const execute=enabled&&form.elements.namedItem('transform_now').value==='1';
      for(const name of ['transform_qty','transform_expiry'])form.elements.namedItem(name).disabled=!execute;
      dialog.querySelector('#inv-transform-now').hidden=!execute;
      dialog.querySelector('#inv-transform-now').style.display=execute?'grid':'none';
      form.querySelector('button.primary').textContent=execute?'Guardar y transformar':'Guardar';
      const target=enabled?itemById(form.elements.namedItem('target_id').value):null;
      const sameTarget=target?.id===rule?.target_id&&!!rule;
      const sourceUnit=sourceMeasure.unit;
      const targetUnit=stockMeasure(target?.name,target?.unit,target).unit;
      for(const [field,label,name,unit,previous,record] of [
        ['min_qty','Cantidad mínima',values.name,values.unit,i.min_qty,source],
        ['source_qty','Cantidad de materia prima por preparación',values.name,values.unit,sameTarget?rule.source_qty:null,source],
        ['target_qty','Cantidad de producto resultante',target?.name,target?.unit,sameTarget?rule.target_qty:null,target],
      ]){
        const control=form.elements.namedItem(field);
        if(field!=='min_qty')control.disabled=!target;
        const displayUnit=stockMeasure(name,unit,record).unit;
        quantityLabel(control,displayUnit?`${label} (${displayUnit})`:label);
        setItemQuantityStep(control,name,field==='min_qty',stockInputValue(name,unit,previous,record)||null,record);
      }
      const count=Number(values.transform_qty);
      dialog.querySelector('#inv-transform-summary').textContent=target?
        `Se descontarán ${fmt(Number(values.source_qty)*count)} ${sourceUnit} de ${values.name} y se ingresarán ${fmt(Number(values.target_qty)*count)} ${targetUnit} de ${target.name}.`:
        'Selecciona el producto resultante para transformar.';
    };
    form.addEventListener('input',update);
    form.addEventListener('change',update);
    update();
  }
  function formItemArea(i) {
    modal(`Cambiar área · ${i.code} · ${i.name}`,itemAreaField(i.area)+sharedAreaNotice(i),values=>
      run('inv.item_area',{id:i.id,area:values.area},'Área actualizada'));
  }
  function newArea() {
    modal('Nueva área',input('name','Nombre del área','text','','required maxlength="40"'),
      v=>run('inv.area_create',v,'Área creada'));
  }
  function newItemCategory() {
    modal('Nueva categoría de insumos',input('name','Nombre de la categoría','text','','required maxlength="120"'),
      v=>run('inv.item_category_create',v,'Categoría de insumos creada'));
  }
  function formUse(i) {
    const step=itemQuantityStep(i.name,i);
    const unit=stockMeasure(i.name,i.unit,i).unit;
    const available=stockUsableValue(i.name,i.unit,i.available,i);
    const field = input('qty',`Cantidad a consumir (${unit})`,'number','',`required min="${step}" step="${step}" max="${available}"`) +
      input('reason','Motivo del consumo','text','','required maxlength="300" placeholder="Actividad del área"');
    modal(i.manual_bar_stock?`Descontar stock · ${i.name}`:`Consumo de ${i.name}`,field,values => run('inv.use',{
      ...values,item_id:i.id,qty:stockQuantityPayload(i.name,i.unit,values.qty,i)
    },'Salida de inventario registrada'),'Registrar salida');
  }
  const chickenCutLabels={pecho:'Pecho',pierna:'Pierna'};
  function formChickenEntry(i) {
    const attrs='required min="0" step="1"';
    modal('Registrar entrada por cortes · '+i.name,
      input('pecho','Cuartos de pecho','number',0,attrs)+
      input('pierna','Cuartos de pierna','number',0,attrs)+
      input('expiry','Vencimiento del lote','date','',i.perishable?'required':''),
      values=>run('inv.receive_chicken_cuts',{...values,item_id:i.id},'Cuartos ingresados al mismo insumo'),
      'Registrar entrada');
  }
  function classifyChicken(lot) {
    const field=`min="0" max="${Math.floor(lot.available)}" step="1" required`;
    modal(`Separar cortes · ${lot.code}`,
      `<p>Cuartos libres en este lote: <b>${fmt(lot.available)}</b>.</p>`+
      input('pecho','Cuartos de pecho','number',0,field)+input('pierna','Cuartos de pierna','number',0,field),
      values=>run('inv.split_chicken_lot',{...values,lot_id:lot.id},'Cortes registrados en el mismo insumo.'),'Registrar cortes');
  }
  function classifyWeight(lot,i) {
    modal(`Clasificar piezas · ${lot.code}`,
      `<p>Peso libre en el lote: <b>${fmt(lot.available*recipeGramFactor(i))} g</b>.</p>`+
      input('grams','Peso por pieza (g)','number','','min="1" step="1" required')+
      input('count','Cantidad de piezas de ese peso','number','','min="1" step="1" required'),
      values=>run('inv.classify_piece_weight',{...values,lot_id:lot.id},'Piezas registradas por peso'),'Clasificar piezas');
  }
  function openItem(i) {
    detail=i.id;refreshPanel();document.getElementById('inventory-detail')?.scrollIntoView({block:'nearest'});
  }
  function lotsPanel(i) {
    const source=itemById(i.base_id)||i;
    const lots = S.lots.filter(l => Number(l.item_id) === Number(source.id));
    const parts=source.chicken_parts;
    const canSplit=parts&&(isAdmin()||S.user.role==='area'&&S.inventory_access_areas.includes(source.area));
    const weight=recipeGramFactor(source);
    const canWeigh=weight&&(isAdmin()||S.user.role==='area'&&S.inventory_access_areas.includes(source.area));
    const lotRows = lots.map(l => [h(l.code)+(l.source_lot_id?`<small class="sub">Del lote LT${String(l.source_lot_id).padStart(4,'0')}</small>`:''),
      ...(parts?[h(chickenCutLabels[l.chicken_cut]||'Sin clasificar')]:[]),h(l.expiry || 'Sin vencimiento'),h(stockQuantity(source,l.reserved)),h(stockQuantity(source,l.available)),
      ...(weight?[l.piece_milli?`${fmt(Math.floor(Math.round(l.available*1000)/l.piece_milli))} piezas de ${fmt(l.piece_milli*weight/1000)} g`:`${fmt(l.available*weight)} g sin clasificar`]:[]),
      ...(canWeigh?[!l.piece_milli&&l.available>0?button('Clasificar piezas',()=>classifyWeight(l,source),'secondary'):'']:[]),
      ...(canSplit?[!l.chicken_cut&&l.available>=1&&(!l.expiry||l.expiry>=(S.calendar_today||S.today))?button('Separar cortes',()=>classifyChicken(l),'secondary'):'']:[])]);
    const canConsume = i.manual_bar_stock?canUseManualBarStock():isAdmin()||
      ['area','atencion','recepcion'].includes(S.user.role)&&S.inventory_access_areas.includes(i.area);
    const actions = (canConsume && stockInputValue(i.name,i.unit,i.available,i)>=itemQuantityStep(i.name,i) ? button(i.manual_bar_stock?'Descontar stock':'Registrar consumo',()=>formUse(i),'primary') : '') +
      (isAdmin() ? button('Editar insumo',()=>formItem(i))+(parts?button('Registrar entrada por cortes',()=>formChickenEntry(source),'primary'):'') : '') +
      button('Cerrar',()=>{ detail=null; refreshPanel(); });
    return panel(`Lotes de ${source.name}`,
      (parts?`<p>Cuartos disponibles · Pecho <b>${fmt(parts.pecho)}</b> · Pierna <b>${fmt(parts.pierna)}</b> · Sin clasificar <b>${fmt(source.available-parts.pecho-parts.pierna)}</b></p>`:'')+
      table(['Lote',...(parts?['Corte']:[]),'Vencimiento','Reservado','Disponible',...(weight?['Piezas por peso']:[]),...(canWeigh?['Clasificar']:[]),...(canSplit?['Acción']:[])],lotRows,'Este insumo aún no tiene lotes con existencias.'),actions);
  }
  function stockTable() {
    const rows = S.items.filter(i=>(!area || i.area===area) && (!category || i.category===category) &&
      (!selectedItem || String(i.id)===selectedItem)).map(i=>[
        h(i.code),`${i.chicken_parts||i.base_id||i.manual_bar_stock?button(i.name,()=>openItem(i),'link'):`<strong>${h(i.name)}</strong>`}${i.base_id?`<small class="sub">${i.factor} cuartos por unidad<br>Stock compartido con ${h(i.base_code)} · ${fmt(i.available_portions)} cuartos disponibles</small>`:""}${i.manual_bar_stock?'<small class="sub">Tragos · Stock manual</small>':''}`,
        h(i.category||'—'),h(i.area),h(i.base_id?formatStockQuantity('Pollo cocido','cuartos',i.reserved*i.factor):stockQuantity(i,i.reserved)),
        `<strong>${h(i.piece_stock?`${fmt(i.available*recipeGramFactor(i))} g`:stockQuantity(i,i.available))}</strong>${i.piece_stock?Object.entries(i.piece_stock).map(([size,count])=>`<small class="sub">${fmt(count)} piezas de ${fmt(Number(size)*recipeGramFactor(i)/1000)} g</small>`).join(''):''}`,
        badge(stockUsableValue(i.name,i.unit,i.available,i)===0 ? 'Agotado' : i.available<=i.min_qty ? 'Stock bajo' : 'Disponible'),
        (isAdmin()?button('Editar',()=>formItem(i),'secondary')+(i.manual_bar_stock?'':button('Cambiar área',()=>formItemArea(i),'secondary')):'')+button('Ver lotes',()=>openItem(i))+
          (i.manual_bar_stock&&i.available>0&&canUseManualBarStock()?button('Descontar stock',()=>formUse(i),'secondary'):'')
      ]);
    return table(['Código','Insumo','Categoría','Área','Reservado','Disponible','Estado','Acciones'],rows,'No hay insumos que coincidan con los filtros.');
  }
  function stockPanel() {
    if(!S.areas.includes(area))area='';
    const categories=inventoryCategories();
    if(!categories.includes(category))category='';
    const filter = `<div class="actions" style="flex-wrap:wrap;margin-bottom:16px">
      <label class="field">Buscar insumo<select id="inv-search">${option('','Todos los insumos',selectedItem)}${S.items.map(i=>option(i.id,`${i.code} · ${i.name}`,selectedItem)).join('')}</select></label>
      <label class="field">Área<select id="inv-area">${option('','Todas las áreas',area)}${S.areas.map(v=>option(v,v,area)).join('')}</select></label>
      <label class="field">Categoría<select id="inv-category">${option('','Todas las categorías',category)}${categories.map(v=>option(v,v,category)).join('')}</select></label>
      </div>`;
    const selected = detail != null && itemById(detail);
    const metrics = `<div class="metrics">${metric(S.items.length,'Insumos en catálogo')}${metric(S.items.filter(i=>i.available<=i.min_qty).length,'En mínimo o agotados')}${metric(S.lots.length,'Lotes con existencias')}</div>`;
    const tools=isAdmin()?`<div class="actions">${button('Nueva área',newArea,'secondary')}${button('Nueva categoría',newItemCategory,'secondary')}${button('Nuevo insumo',()=>formItem(),'primary')}</div>`:'';
    return metrics + panel('Existencias por insumo',filter+'<div id="inv-results">'+stockTable()+'</div>',tools) +
      (selected ? '<div id="inventory-detail">'+lotsPanel(selected)+'</div>' : '');
  }

  function recipeGramFactor(ingredient) {
    const unit=String(ingredient?.unit||'').trim().toLowerCase();
    if(potatoStep(ingredient?.name,unit))return 0;
    if(['kg','kgs','kilo','kilos','kilogramo','kilogramos'].includes(unit))return 1000;
    if(['g','gramo','gramos'].includes(unit))return 1;
    return 0;
  }
  function recipeRow(line={}) {
    const ingredient=itemById(line.item_id);
    const grams=recipeGramFactor(ingredient);
    const defaultPiece=grams&&ingredient?.default_piece_grams?Math.round(ingredient.default_piece_grams*1000/grams):0;
    const sizes=grams?[...new Set([defaultPiece,...(ingredient?.piece_sizes||[])].filter(Boolean))]:[];
    const originalGrams=grams&&line.qty!=null?Number((line.qty*grams).toFixed(3)):'';
    const choice=sizes.includes(line.piece_milli)?line.piece_milli:sizes[0];
    const unit=grams?(choice?'piezas':'g'):stockMeasure(ingredient?.name,ingredient?.unit,ingredient).unit;
    const value=choice?(line.qty!=null?Math.max(1,Math.round(line.qty*1000/(line.piece_milli||ingredient.display_unit_milli||choice))):1):
      grams?originalGrams:stockInputValue(ingredient?.name,ingredient?.unit,line.qty,ingredient);
    const step=grams?(Number.isInteger(Number(value))?1:'any'):quantityInputStep(ingredient?.name,ingredient,value||null);
    const choices=sizes.length?`<label class="field">Peso por pieza (Inventario)<select data-inventory-weight>
      ${sizes.map(size=>option(size,`${fmt(size*grams/1000)} g${size===defaultPiece?' · habitual':''}`,choice)).join('')}</select></label>`:'';
    return `<div class="grid2" data-recipe-line data-previous-item="${h(line.item_id)}" data-previous-qty="${h(value)}" data-previous-base="${h(line.qty)}" style="align-items:end;margin:8px 0;grid-template-columns:minmax(0,2fr) minmax(82px,1fr) auto">
      <div><label class="field">Insumo<select data-recipe-item required>${option('','Seleccionar',line.item_id)}${itemOptions(S.items.filter(i=>!i.manual_bar_stock)).map(([v,label])=>option(v,label,line.item_id)).join('')}</select></label>${choices}</div>
      <div><label class="field"><span>Cantidad${unit?' ('+h(unit)+')':''}</span><input data-recipe-qty type="number" required min="${step==="any"?0:step}" step="${step}" value="${h(value)}"></label>
      ${grams&&!sizes.length?`<label><input type="checkbox" data-exact-weight ${line.piece_milli?'checked':''}> Exigir una pieza de ese peso</label>`:''}</div>
      <button type="button" class="btn secondary" data-recipe-remove aria-label="Quitar insumo">Quitar</button></div>`;
  }
  function formProduct(prod={}) {
    const presets=(S.portion_groups||[]).map(group=>[ [1,0.5,'¼ pollo'],[2,1.5,'½ pollo'],[4,3,'1 pollo'] ].map(([portions,potato,label])=>button(label,()=>{
      const rows=document.querySelector('#inv-recipe-rows');
      for(const row of rows.querySelectorAll('[data-recipe-line]')){
        const id=Number(row.querySelector('[data-recipe-item]').value);
        if(!id||id===group.base_id||id===group.potato_id)row.remove();
      }
      rows.insertAdjacentHTML('beforeend',recipeRow({item_id:group.base_id,qty:portions})+recipeRow({item_id:group.potato_id,qty:potato}));
    })).join('')).join('');
    const fields = input('name','Nombre del producto','text',prod.name || '','required maxlength="100"') +
      input('category','Categoría','text',prod.category || '','required list="categorias-carta" maxlength="120"') +
      `<datalist id="categorias-carta">${(S.menu_categories||[]).map(c=>`<option value="${h(c)}"></option>`).join('')}</datalist>` +
      input('price','Precio de venta (S/)','number',prod.price ?? '','min="0.01" step="0.01" required') +
      select('delivery_method','Forma de entrega',[['auto','Automática según el producto'],['direct','Entrega directa por el mesero (Barra)']],prod.direct_delivery?'direct':'auto') +
      `<fieldset data-manual-drink class="full"><legend>Stock manual de Barra</legend>
        ${select('manual_stock_item_id','Insumo de Barra',[['','Seleccionar insumo'],...itemOptions(S.items.filter(i=>i.area==='Barra'))],prod.manual_stock_item_id)}
        <p class="muted">Administración y Barra registran las salidas en Inventario. El cobro registra el importe en Caja.</p></fieldset>
      <fieldset data-auto-stock class="full"><legend>Insumos por unidad vendida</legend>
        ${select('prep_area','Área responsable',[['','Según la categoría'],...asOptions(S.preparation_areas)],prod.prep_area||'')}
        <div class="actions">${presets}</div><div id="inv-recipe-rows">${(prod.recipe?.length?prod.recipe:[{}]).map(recipeRow).join('')}</div>
        <button type="button" class="btn secondary" data-recipe-add>Agregar insumo</button></fieldset>`;
    const dialog=modal(prod.id ? `Editar ${prod.code}` : 'Nuevo producto de carta',fields, values=>{
      if(values.manual_stock_item_id){
        return run('inv.product',{...values,recipe:[],...(prod.id?{id:prod.id}:{})},'Trago guardado');
      }
      const recipe=Array.from(document.querySelectorAll('#inv-recipe-rows [data-recipe-line]'),row=>{
        const id=row.querySelector('[data-recipe-item]').value;
        const ingredient=itemById(id);
        const value=row.querySelector('[data-recipe-qty]').value;
        const same=id===row.dataset.previousItem;
        const piece=row.querySelector('[data-inventory-weight]')?.value;
        if(piece)return {item_id:id,qty:{inventory_piece:piece,count:value}};
        if(recipeGramFactor(ingredient)){
          const exact_weight=!!row.querySelector('[data-exact-weight]')?.checked;
          return {item_id:id,exact_weight,qty:!exact_weight&&same&&value===row.dataset.previousQty?Number(row.dataset.previousBase):{grams:value}};
        }
        return {item_id:id,qty:stockQuantityPayload(ingredient?.name,ingredient?.unit,value,ingredient,same?Number(row.dataset.previousBase):null)};
      });
      return run('inv.product',{...values,recipe,...(prod.id ? {id:prod.id} : {})},'Producto y receta guardados');
    });
    const form=dialog.querySelector('form');
    const manual=form.querySelector('[data-manual-drink]'),automatic=form.querySelector('[data-auto-stock]');
    const updateStockControls=()=>{
      const isDrink=form.elements.category.value.trim().toLowerCase()==='tragos';
      manual.hidden=manual.disabled=!isDrink;
      automatic.hidden=automatic.disabled=isDrink;
      manual.style.display=isDrink?'':'none';
      automatic.style.display=isDrink?'none':'';
      form.elements.manual_stock_item_id.required=isDrink;
    };
    form.elements.category.addEventListener('input',updateStockControls);
    updateStockControls();
    form.addEventListener('input',event=>{
      const row=event.target.closest('[data-recipe-line]');
      if(!row)return;
      const selected=row.querySelector('[data-recipe-item]').value;
      if(event.target.matches('[data-recipe-item]')){
        const index=Array.from(row.parentElement.children).indexOf(row);
        const parent=row.parentElement;
        row.outerHTML=recipeRow({item_id:Number(selected)||null});
        parent.children[index].querySelector('[data-inventory-weight], [data-recipe-qty]').focus();
        return;
      }
      const ingredient=itemById(selected);
      const field=row.querySelector('[data-recipe-qty]');
      const grams=recipeGramFactor(ingredient);
      if(row.querySelector('[data-inventory-weight]'))return;
      if(grams){
        field.step=selected===row.dataset.previousItem&&field.value===row.dataset.previousQty&&!Number.isInteger(Number(field.value))?'any':'1';
        field.min=field.step==='any'?'0':'1';
        return;
      }
      setItemQuantityStep(field,ingredient?.name,false,
        selected===row.dataset.previousItem?row.dataset.previousQty:null,ingredient);
    });
  }
  function productPanel() {
    const openProducts=new Set(S.orders.filter(o=>["Reservado","Por revisar"].includes(o.status))
      .flatMap(o=>o.lines.map(line=>line.product_id)));
    const rows=S.products.map(p=>[
      `<strong>${h(p.name)}</strong><br><small class="muted">${h(p.code)}</small>`,h(p.category),h(p.prep_area)+(p.direct_delivery?'<small class="sub">Entrega el mesero</small>':''),cash(p.price),
      p.manual_stock_item_id?h(itemById(p.manual_stock_item_id)?.name||'Insumo de Barra'):(p.recipe || []).map(row=>{const i=itemById(row.item_id);const grams=recipeGramFactor(i);
        return i?`${h(i.name)} · ${h(grams?`${fmt(row.qty*grams)} g`:stockQuantity(i,row.qty))}`:'';}).filter(Boolean).join('<br>'),
      p.manual_stock_item_id?'Stock manual':fmt(p.available),button('Editar',()=>formProduct(p))+
        (openProducts.has(p.id)||p.variants?.some(variant=>openProducts.has(variant.id))
          ?'<small class="sub">En una comanda abierta</small>':button('Eliminar de la carta',()=>modal(
        'Eliminar '+p.name,'<p>El producto dejará de aparecer en la Carta. Sus ventas quedarán en el historial.</p>',
        ()=>run('inv.archive_product',{id:p.id},'Producto eliminado de la carta'),'Eliminar producto'),'danger'))
    ]);
    const create=S.items.length ? button('Nuevo producto',()=>formProduct(),'primary') : button('Registrar primer insumo',()=>formItem(),'primary');
    return panel('Carta y recetas',table(['Producto','Categoría','Área','Precio','Receta por unidad','Porciones posibles','Acción'],rows,'La carta está vacía. Registra insumos para crear una receta.'),
      `<div class="actions">${button('Nueva área',newArea,'secondary')}${create}</div>`);
  }
  function categoryForm(previous){
    modal(previous?"Renombrar categoría":"Nueva categoría",input("name","Nombre","text",previous||"","required maxlength=120"),
      v=>run("inv.menu_category",{name:v.name,previous},"Categoría guardada"));
  }
  pages.carta=()=>{
    if(S.user.role==="area")return panel(S.areas.length?"Productos de "+S.areas[0]:"Productos asignados",table(["Producto","Categoría"],
      (S.area_menu||[]).map(p=>[h(p.name),h(p.category)]),"Todavía no hay productos asignados a esta área."));
    return productPanel()+panel("Categorías",table(["Categoría","Acción"],S.menu_categories.map(c=>[h(c),c==="Tragos"?"Stock manual de Barra":button("Renombrar",()=>categoryForm(c),"link")])),
      button("Nueva categoría",()=>categoryForm(""),"primary"));
  };
  function formPortions() {
    const items=itemOptions(S.items.filter(i=>!i.base_id));
    const products=[['','Sin asignar'],...S.products.map(p=>[p.id,`${p.code} · ${p.name}`])];
    const group=S.portion_groups?.[0]||{};
    const fields=select('raw_id','Pollo crudo',items,group.raw_id)+
      select('base_id','Stock de cuartos de pollo cocido',items,group.base_id)+
      select('potato_id','Papa (kg)',items,group.potato_id)+
      select('quarter_product_id','Producto de carta de ¼ pollo',products)+
      select('half_product_id','Producto de carta de ½ pollo',products)+
      select('whole_product_id','Producto de carta de 1 pollo',products)+
      '<p>Dos cuartos equivalen a un medio y cuatro a un entero. Se muestran como stock compartido. La transformación convierte 1 pollo crudo en 1 entero cocido (4 cuartos). Papa por plato: 0,5 kg, 1,5 kg y 3 kg. Las recetas se aplican a nuevas comandas.</p>';
    modal('Equivalencias de pollo',fields,values=>run('inv.portions',values,'Equivalencias y recetas guardadas'));
  }
  function formRule() {
    const source=itemOptions(S.items.filter(i=>i.transformable));
    const fields=select('source_id','Materia prima',source) +
      input('source_qty','Cantidad consumida','number',1,'min="0.001" step="0.001" required') +
      select('target_id','Insumo preparado',itemOptions(S.items)) +
      input('target_qty','Cantidad producida','number',1,'min="0.001" step="0.001" required');
    const dialog=modal('Equivalencia de preparación',fields,values=>{
      for(const side of ['source','target']){
        const selected=itemById(values[side+'_id']);
        values[side+'_qty']=stockQuantityPayload(selected?.name,selected?.unit,values[side+'_qty'],selected);
      }
      return run('inv.rule',values,'Equivalencia guardada');
    });
    const form=dialog.querySelector('form');
    const update=()=>{
      for(const side of ['source','target']){
        const selected=itemById(form.elements.namedItem(side+'_id').value);
        const field=form.elements.namedItem(side+'_qty');
        const unit=stockMeasure(selected?.name,selected?.unit,selected).unit;
        quantityLabel(field,`Cantidad ${side==='source'?'consumida':'producida'}${unit?' ('+unit+')':''}`);
        setItemQuantityStep(field,selected?.name,false,null,selected);
      }
    };
    form.addEventListener('change',update);
    update();
  }
  function transformPanel() {
    const rows = S.rules.map(r=>{
      const raw=itemById(r.source_id),prepared=itemById(r.target_id);
      return [h(r.code),`${h(stockQuantity(raw,r.source_qty))} · ${h(raw.name)}`,`${h(stockQuantity(prepared,r.target_qty))} · ${h(prepared.name)}`,
        button('Preparar',()=>{
          const fields=input('qty','Número de preparaciones','number',1,'min="1" step="1" required') +
            input('expiry','Vencimiento del preparado','date','','');
          modal(`Preparar ${prepared.name}`,fields,values=>run('inv.transform',{...values,rule_id:r.id},'Transformación registrada'),'Registrar preparación');
        })];
    });
    return panel('Transformaciones por equivalencia',table(['Código','Materia prima','Resultado','Acción'],rows,'Aún no hay equivalencias para esta área.'),
      (isAdmin() && S.items.some(i=>i.transformable) ? button('Definir equivalencia',formRule,'primary') : '')+(isAdmin()?button('Equivalencias de pollo',formPortions):''));
  }
  function inventoryPanel() {
    const tabs=[['stock','Existencias']];
    if (isAdmin()) tabs.push(['products','Carta y recetas']);
    if (S.can_prepare) tabs.push(['transform','Transformaciones']);
    const nav=tabs.length>1 ? '<nav class="actions" aria-label="Vistas de inventario">'+tabs.map(([id,label])=>button(label,()=>showTab(id),tab===id ? 'primary' : 'secondary')).join('')+'</nav>' : '';
    const body=tab==='products' ? productPanel() : tab==='transform' ? transformPanel() : stockPanel();
    return nav+body;
  }
  pages.inventario=()=>{
    resetForUser();
    return '<section class="stack" id="inventory-module">'+inventoryPanel()+'</section>';
  };

  function moveFilters() {
    const form=input('start','Desde','date',historyFilter.start || '') + input('end','Hasta','date',historyFilter.end || '') +
      select('area','Área',[['','Todas las áreas'],...asOptions(S.areas)],historyFilter.area || '') +
      select('item_id','Insumo',[['','Todos los insumos'],...itemOptions(S.items)],historyFilter.item_id || '');
    modal('Filtrar movimientos',form,async values=>{
      const r=await api('inv.history',values);
      historyFilter=values; moves=r.movements; refreshMoves();
    },'Aplicar filtros');
  }
  function refreshMoves() {
    const slot=document.getElementById('inventory-history');
    if(slot) {
      slot.innerHTML=historyPanel();
      prune();
    }
  }
  function historyPanel() {
    const list=moves ?? S.movements;
    const rows=list.map(m=>[
      `<strong>${h(m.code)}</strong><br><small class="muted">${h(m.at)}</small>`,
      `${h(m.item)}<br><small class="muted">${h(m.lot_code)} · ${h(m.area)}</small>`,
      badge(m.qty>0 ? 'Entrada' : 'Salida'),`<strong>${m.qty>0 ? '+' : ''}${h(formatStockQuantity(m.item,m.unit,m.qty,m))}</strong>`,
      `${h(m.reason)}<br><small class="muted">${h(m.ref || '')}</small>`,h(m.operator)
    ]);
    const criteria=[historyFilter.start && 'Desde '+historyFilter.start,historyFilter.end && 'Hasta '+historyFilter.end,historyFilter.area,
      historyFilter.item_id && itemById(historyFilter.item_id)?.name].filter(Boolean);
    const title=moves===null ? 'Últimos movimientos' : 'Movimientos consultados';
    const content=(criteria.length ? '<p class="muted">'+criteria.map(h).join(' · ')+'</p>' : '')+
      table(['Movimiento','Insumo / lote','Tipo','Cantidad','Motivo y referencia','Responsable'],rows,'No se encontraron movimientos.');
    return panel(title,content,(moves!==null ? button('Ver recientes',()=>{historyFilter={}; moves=null; refreshMoves();}) : '')+button('Filtrar historial',moveFilters,'primary'));
  }
  pages.movimientos=()=>{
    resetForUser();
    return '<section id="inventory-history">'+historyPanel()+'</section>';
  };

  document.addEventListener('click',e=>{
    if(e.target.closest('[data-recipe-add]')) document.getElementById('inv-recipe-rows')?.insertAdjacentHTML('beforeend',recipeRow());
    if(e.target.closest('[data-recipe-remove]')) e.target.closest('[data-recipe-line]')?.remove();
  });
  document.addEventListener('change',e=>{
    if(!['inv-search','inv-area','inv-category'].includes(e.target.id)) return;
    if(e.target.id==='inv-search') selectedItem=e.target.value;
    else if(e.target.id==='inv-area') area=e.target.value;
    else category=e.target.value;
    document.getElementById('inv-results').innerHTML=stockTable();
    prune();
  });
})();

