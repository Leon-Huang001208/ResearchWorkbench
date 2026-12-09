import { calculateRangeStatistics } from './asset-range-statistics.mjs';
import { formatAssetMagnitude, formatAssetVolume, assetPriceClass, assetChangeClass } from './asset-format.mjs';
import { escapeHTML as e } from './markdown.mjs';
import { safeLog } from './core.mjs';

const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
const COLUMNS = [
  [['changePct','涨跌幅'],['industryComparisonPct','行业对比'],['changeAmount','涨跌'],['previousClose','前收盘价'],['close','收盘价'],['meanPrice','原始均价'],['amplitudePct','振幅'],['amount','成交额'],['volume','成交量'],['turnoverPct','区间换手'],['dailyTurnoverPct','日均换手']],
  [['annualizedPct','年化收益率'],['maxDrawdownPct','极值回撤'],['maxRisePct','极值上涨'],['open','开盘价'],['high','最高价'],['low','最低价'],['upCount','阳线'],['downCount','阴线'],['flatCount','平线'],['maxVolume','最大量'],['minVolume','最小量']],
];
const TIMESHARE_COLUMNS = [
  [['changePct','涨跌幅'],['changeAmount','涨跌'],['close','收盘价'],['meanPrice','均价'],['amplitudePct','振幅'],['amount','成交额'],['volume','成交量'],['turnoverPct','换手率']],
  [['open','开盘价'],['high','最高价'],['low','最低价'],['upCount','上涨分钟'],['downCount','下跌分钟'],['maxVolume','最大量'],['minVolume','最小量']],
];
const REASONS = {range_dates_invalid:'日期无效或未填写',range_empty:'所选区间没有已取得行情',range_daily_required:'缺少日线底稿',industry_benchmark_unverified:'行业分类及基准未核实',previous_close_adjacency_unverified:'同版本前收相邻关系未核实',raw_mean_basis_or_input_unverified:'原始量额与价格基础未核实',range_scan_incomplete:'日期扫描范围不完整',amount_unit_unverified:'成交额单位未核实',volume_unit_unverified:'成交量单位未核实',turnover_unit_unverified:'换手单位未核实',minute_annualized_not_applicable:'分钟级区间不计算年化收益率',minute_turnover_not_provided:'缺少流通股本或逐根换手率'};
const reasonText = code => REASONS[code] || '必需数据或覆盖未完整取得';
const isTimeshareContext = context => context?.metadata?.chartMode === 'timeshare';
const isMinuteContext = context => Boolean(context?.metadata?.minute_k || isTimeshareContext(context));
const formatMinuteLabel = value => {
  const text = String(value || '');
  return text.length >= 16 ? `${text.slice(0, 10)} ${text.slice(11, 16)}` : text;
};
const formatTimeOnly = value => {
  const text = String(value || '');
  return text.length >= 16 ? text.slice(11, 16) : text;
};
const toDatetimeLocal = value => {
  const text = String(value || '');
  return text.length >= 16 ? `${text.slice(0, 10)}T${text.slice(11, 16)}` : text;
};
const normalizeMinuteInput = (value, rows = []) => {
  const text = String(value || '').trim();
  if (!text) return '';
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})$/.test(text)) return text;
  if (/^\d{2}:\d{2}$/.test(text)) {
    const exactTime = rows.find(r => typeof r?.date === 'string' && r.date.slice(11, 16) === text);
    if (exactTime) return exactTime.date;
    const dayPrefix = rows[0]?.date?.slice(0, 10) || '';
    return dayPrefix ? `${dayPrefix}T${text}:00+08:00` : text;
  }
  const prefix = text.slice(0, 16).replace(' ', 'T');
  const exact = rows.find(r => typeof r?.date === 'string' && r.date.startsWith(prefix));
  if (exact) return exact.date;
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(prefix) ? `${prefix}:00+08:00` : text;
};
const consume = event => {event.preventDefault?.();event.stopImmediatePropagation?.();event.stopPropagation?.();};
const SELECTION_BOX_MARKUP = '<div class="asset-range-box-handle is-left" data-asset-range-resize="left" title="拖拽调整起始日期"></div><div class="asset-range-box-body" data-asset-range-box-move title="拖动平移区间"></div><div class="asset-range-box-handle is-right" data-asset-range-resize="right" title="拖拽调整结束日期"></div><button type="button" class="asset-range-box-close" data-asset-range-close aria-label="关闭区间选区" title="关闭区间">×</button>';

/** Range state deliberately has no reference to viewport, selected-date or chips mutations. */
export function createRangeController({host,getContext,onAnalyzeRange=null,logger=safeLog}) {
  let selection=null, result=null, gesture=null, position=null, floating=null, boxDrag=null, disposed=false, suppressClick=false, suppressContextMenuUntil=0;
  let cardNode=null, portaled=false;
  const portalListeners=[];
  const find=selector=>{
    if(selector==='[data-asset-range-card]')return cardNode||host?.querySelector?.(selector)||null;
    const direct=host?.querySelector?.(selector);
    if(direct)return direct;
    return portaled&&cardNode?.querySelector?cardNode.querySelector(selector):null;
  };
  const report=(action,status='ok')=>{try{logger(`asset_range_${action}`,{status});}catch{/* Logging cannot interrupt chart gestures. */}};
  const guarded=(action,fn)=>{try{return disposed?false:fn();}catch{report(action,'error');return false;}};
  const point=event=>{const rect=host.getBoundingClientRect();return {x:event.clientX-rect.left,y:event.clientY-rect.top};};
  const viewport=()=>{
    const rect=host.getBoundingClientRect();
    const view=host.ownerDocument?.defaultView;
    const mobile=view?.matchMedia?.('(max-width: 619px)')?.matches===true;
    const hasViewport=Number.isFinite(view?.innerWidth)&&Number.isFinite(view?.innerHeight);
    return {rect,view,mobile,hasViewport};
  };
  const dragPoint=event=>viewport().hasViewport?{x:event.clientX,y:event.clientY}:point(event);
  const inPlot=(p,plot)=>plot && p.x>=plot.left && p.x<=plot.left+plot.width && p.y>=plot.top && p.y<=plot.top+plot.height;
  const barRange=(context,a,b)=>{
    const first=context.displayBars[Math.min(a,b)],last=context.displayBars[Math.max(a,b)];
    return first && last ? {startDate:first.source_start_date||first.date,endDate:last.source_end_date||last.date}:null;
  };
  const selectionBarBounds=(context,sel=selection)=>{
    if(!sel||!context?.displayBars?.length)return null;
    let first=-1,last=-1;
    for(let i=0;i<context.displayBars.length;i+=1){
      const bar=context.displayBars[i];
      const barStart=bar.source_start_date||bar.date;
      const barEnd=bar.source_end_date||bar.date;
      if(barEnd>=sel.startDate&&barStart<=sel.endDate){
        if(first===-1)first=i;
        last=i;
      }
    }
    return first!==-1?{startIdx:first,endIdx:last}:null;
  };
  const indexAt=(context,x)=>clamp(Math.round(context.indexAt(clamp(x,context.plot.left,context.plot.left+context.plot.width))),context.visibleStart,context.visibleEnd-1);
  const focusChart=()=>find('[data-asset-echarts]')?.focus?.({preventScroll:true});
  const activeSession=()=>floating||boxDrag||gesture;
  const matchingPointer=(event,active=activeSession())=>!active||((active.id??active.pointerId)==null?event.pointerId==null:event.pointerId===(active.id??active.pointerId));
  function detachPortalListeners(){
    for(const [node,name,fn,options] of portalListeners.splice(0)){
      try{node.removeEventListener?.(name,fn,options);}catch{/* Cleanup must not throw. */}
    }
  }
  function syncCardPortal(card,layer){
    if(!card)return;
    cardNode=card;
    const body=host?.ownerDocument?.body;
    const {mobile,hasViewport}=viewport();
    const shouldPortal=Boolean(body?.appendChild && hasViewport && !mobile && selection);
    if(shouldPortal && !portaled){
      if(card.parentNode!==body)body.appendChild(card);
      portaled=true;
      if(card.addEventListener){
        const bind=(name,fn,options)=>{card.addEventListener(name,fn,options);portalListeners.push([card,name,fn,options]);};
        bind('pointerdown',event=>handle(event),true);
        bind('lostpointercapture',event=>capture(event),true);
        bind('click',event=>handle(event),false);
        bind('change',event=>handle(event),false);
      }
    }else if(!shouldPortal && portaled){
      detachPortalListeners();
      portaled=false;
      if(layer?.appendChild && card.parentNode!==layer)layer.appendChild(card);
      else if(card.parentNode===body)body.removeChild?.(card);
    }
  }
  const initialCardPosition=(context,anchorPlotX)=>{
    const {rect,view,hasViewport}=viewport();
    const card=find('[data-asset-range-card]');
    const measuredWidth=card?.getBoundingClientRect?.().width;
    const cardWidth=measuredWidth>0?measuredWidth:440;
    if(hasViewport){
      const anchorClientX=rect.left+anchorPlotX;
      const anchorClientY=rect.top+(context.plot?.top||0)+18;
      const rightCandidate=anchorClientX+24;
      const leftCandidate=anchorClientX-cardWidth-24;
      const x=rightCandidate+cardWidth+8<=view.innerWidth?rightCandidate:leftCandidate>=8?leftCandidate:rightCandidate;
      return {x,y:anchorClientY};
    }
    return {x:anchorPlotX+12,y:(context.plot?.top||0)+18};
  };
  function releaseFloating(){
    const previous=floating;floating=null;
    if(previous){try{previous.node.releasePointerCapture?.(previous.id);}catch{report('capture_release','error');}}
  }
  function releaseBoxDrag(){
    const previous=boxDrag;boxDrag=null;
    if(previous){try{previous.node.releasePointerCapture?.(previous.id);}catch{report('capture_release','error');}}
  }
  function clear(focus=true){
    const changed=Boolean(gesture||selection||floating||boxDrag);
    gesture=null;selection=null;result=null;position=null;suppressContextMenuUntil=0;
    releaseFloating();releaseBoxDrag();render();
    if(focus)focusChart();
    if(changed)report('clear');
    return true;
  }
  function cancel(){
    if(!gesture && !floating && !boxDrag)return false;
    if(gesture){
      selection=gesture.previousSelection;
      result=gesture.previousResult;
      position=gesture.previousPosition;
      gesture=null;
      suppressContextMenuUntil=0;
    }
    if(boxDrag){
      selection=boxDrag.previousSelection;
      result=boxDrag.previousResult;
      releaseBoxDrag();
    }
    releaseFloating();
    render();report('cancel');return true;
  }
  function constrain(){
    if(!position)return;
    const {rect,view,mobile,hasViewport}=viewport();
    const card=find('[data-asset-range-card]');
    if(mobile){
      if(card?.style)card.style.maxHeight='none';
      return;
    }
    const measured=card?.getBoundingClientRect?.();
    const size={
      width:measured?.width>0?measured.width:440,
      height:measured?.height>0?measured.height:420,
    };
    if(hasViewport){
      const pad=8;
      const availableHeight=Math.max(160,view.innerHeight-pad*2);
      if(card?.style)card.style.maxHeight=`${availableHeight}px`;
      position={
        x:clamp(position.x,pad,Math.max(pad,view.innerWidth-size.width-pad)),
        y:clamp(position.y,pad,Math.max(pad,view.innerHeight-Math.min(size.height,availableHeight)-pad)),
      };
    }else{
      const visibleTop=Math.max(0,-rect.top);
      const visibleBottom=!Number.isFinite(view?.innerHeight)?rect.height:Math.min(rect.height,view.innerHeight-rect.top-8);
      const availableHeight=Math.max(0,visibleBottom-visibleTop);
      if(card?.style)card.style.maxHeight=`${availableHeight}px`;
      position={
        x:clamp(position.x,0,Math.max(0,rect.width-size.width)),
        y:clamp(position.y,visibleTop,Math.max(visibleTop,visibleBottom-Math.min(size.height,availableHeight))),
      };
    }
    if(card?.style){card.style.left=`${position.x}px`;card.style.top=`${position.y}px`;}
  }
  function render(){return guarded('render',()=>{
    const context=getContext(),layer=find('[data-asset-range-layer]'),box=find('[data-asset-range-selection]'),card=find('[data-asset-range-card]');
    if(!context){
      if(layer)layer.hidden=true;
      if(box)box.hidden=true;
      if(card){syncCardPortal(card,layer);card.hidden=true;}
      return true;
    }
    if(layer)layer.hidden=!selection&&!gesture;
    if(box){
      let left=null,right=null;
      const barStep=context.plot
        ? (context.visibleEnd-context.visibleStart>1
            ? Math.abs(context.pixelAt(context.visibleStart+1)-context.pixelAt(context.visibleStart))||context.plot.width/Math.max(1,context.visibleEnd-context.visibleStart)
            : context.plot.width)
        : 0;
      const spanBounds=(lo,hi)=>{
        const pxLo=context.pixelAt(lo),pxHi=context.pixelAt(hi);
        if(lo===hi){
          const half=Math.max(4,Math.min(10,barStep*0.22));
          return [pxLo-half,pxHi+half];
        }
        return [Math.min(pxLo,pxHi),Math.max(pxLo,pxHi)];
      };
      if(gesture && context.plot){
        [left,right]=spanBounds(Math.min(gesture.index,gesture.endIndex),Math.max(gesture.index,gesture.endIndex));
      }else if(selection && context.plot){
        const indices=context.displayBars.map((bar,i)=>({bar,i})).filter(({bar,i})=>i>=context.visibleStart&&i<context.visibleEnd&&(bar.source_end_date||bar.date)>=selection.startDate&&(bar.source_start_date||bar.date)<=selection.endDate).map(({i})=>i);
        if(indices.length)[left,right]=spanBounds(indices[0],indices.at(-1));
      }
      box.hidden=left===null||!context.plot;
      box.classList?.toggle?.('is-gesturing',Boolean(gesture));
      box.classList?.toggle?.('is-interactive',Boolean(!gesture && selection && !box.hidden));
      box.classList?.toggle?.('is-dragging',Boolean(boxDrag));
      const boxMarkup=!gesture && selection && !box.hidden ? SELECTION_BOX_MARKUP : '';
      if(box.dataset?.rangeBoxMarkup!==boxMarkup){
        box.innerHTML=boxMarkup;
        if(box.dataset)box.dataset.rangeBoxMarkup=boxMarkup;
      }
      if(!box.hidden){
        const plot=context.plot;
        left=clamp(left,plot.left,plot.left+plot.width);
        right=clamp(right,plot.left,plot.left+plot.width);
        Object.assign(box.style,{left:`${left}px`,top:`${plot.top}px`,width:`${Math.max(2,right-left)}px`,height:`${plot.height}px`});
      }
    }
    if(card){
      syncCardPortal(card,layer);
      card.hidden=!selection;
      card.classList?.toggle?.('is-gesturing',Boolean(gesture));
      card.classList?.toggle?.('is-dragging',Boolean(floating));
      if(selection && result){
        const value=(key,metric)=>{
          if(metric.status!=='ok')return '未取得';
          if(['volume','maxVolume','minVolume'].includes(key))return formatAssetVolume(metric.value,metric.unit,context.metadata.assetIdentity);
          if(key==='amount')return formatAssetMagnitude(metric.value,metric.unit,'',{compact:true});
          return `${Number(metric.value).toFixed(metric.unit==='count'?0:2)}${metric.unit==='percent'?'%':''}`;
        };
        const timeshareMode=isTimeshareContext(context)||Boolean(result.range.isTimeshare);
        const activeColumns=timeshareMode?TIMESHARE_COLUMNS:COLUMNS;
        const fields=activeColumns.map(column=>`<dl>${column.map(([key,label])=>{const m=result.metrics[key],coverage=m.coverage;const missing=m.status!=='ok';const title=[m.definition,m.unit?`来源单位：${m.unit}`:'',missing?reasonText(m.reason):'',`${coverage.validCount}/${coverage.expectedCount}条${coverage.scanComplete?'，扫描完整':'，扫描未完整核实'}`].filter(Boolean).join('；');const tone=['changePct','changeAmount','annualizedPct','maxDrawdownPct','maxRisePct'].includes(key)?assetChangeClass(m.value):m.unit==='price'?assetPriceClass(m.value,result.metrics.previousClose.value):'';return `<div title="${e(title)}"><dt>${label}</dt><dd class="${tone}">${e(value(key,m))}</dd></div>`;}).join('')}</dl>`).join('');
        const minuteMode=isMinuteContext(context)||Boolean(result.range.isMinute);
        const singleDayTimeshare=timeshareMode&&!result.range.multiDay&&!context.metadata?.timeshareTimeline?.multiDay;
        const inputType=singleDayTimeshare?'time':minuteMode?'datetime-local':'date';
        const startInputVal=singleDayTimeshare?formatTimeOnly(selection.startDate):minuteMode?toDatetimeLocal(selection.startDate):selection.startDate;
        const endInputVal=singleDayTimeshare?formatTimeOnly(selection.endDate):minuteMode?toDatetimeLocal(selection.endDate):selection.endDate;
        const stepUnit=timeshareMode?'一分钟':minuteMode?'一根K线':'一个交易日';
        const summaryText=result.range.startDate
          ? singleDayTimeshare
            ? `${e(formatTimeOnly(result.range.startDate))} — ${e(formatTimeOnly(result.range.endDate))} · ${result.range.count}分钟`
            : timeshareMode
              ? `${e(formatMinuteLabel(result.range.startDate))} — ${e(formatMinuteLabel(result.range.endDate))} · ${result.range.count}分钟`
              : minuteMode
                ? `${e(formatMinuteLabel(result.range.startDate))} — ${e(formatMinuteLabel(result.range.endDate))} · ${result.range.count}根K线`
                : `${e(result.range.startDate)} — ${e(result.range.endDate)} · ${result.range.count}个交易日`
          : e(reasonText(result.diagnostics[0]));
        const aiBtn=typeof onAnalyzeRange==='function'&&result.range.count>0
          ? '<button type="button" class="asset-range-ai-btn" data-asset-range-ai title="携带本区间统计与同期公告发起 AI 归因复盘">AI 归因 ↗</button>'
          : '';
        const markup=`<header data-asset-range-drag><strong>区间统计</strong><div class="asset-range-head-actions">${aiBtn}<button type="button" data-asset-range-close aria-label="关闭区间统计">×</button></div></header><div class="asset-range-dates"><label>起始<div class="asset-range-date-control"><button type="button" class="asset-range-step" data-asset-range-step="start:-1" aria-label="起始时间前移${stepUnit}">◀</button><input type="${inputType}" data-asset-range-start value="${e(startInputVal)}"><button type="button" class="asset-range-step" data-asset-range-step="start:1" aria-label="起始时间后移${stepUnit}">▶</button></div></label><label>结束<div class="asset-range-date-control"><button type="button" class="asset-range-step" data-asset-range-step="end:-1" aria-label="结束时间前移${stepUnit}">◀</button><input type="${inputType}" data-asset-range-end value="${e(endInputVal)}"><button type="button" class="asset-range-step" data-asset-range-step="end:1" aria-label="结束时间后移${stepUnit}">▶</button></div></label></div><p class="asset-range-period" role="status">${summaryText}</p><div class="asset-range-fields">${fields}</div>`;
        if(card.dataset?.rangeMarkup!==markup){card.innerHTML=markup;if(card.dataset)card.dataset.rangeMarkup=markup;}
        constrain();
      }
    }
    return true;
  });}
  function commitRange(context,startDate,endDate,emitReport=true){
    if(!context)return false;
    const minuteMode=isMinuteContext(context);
    const requested=minuteMode
      ? {startDate:normalizeMinuteInput(startDate,context.daily),endDate:normalizeMinuteInput(endDate,context.daily)}
      : {startDate,endDate};
    const calculated=calculateRangeStatistics(context.daily,requested,context.metadata);
    // Commit the date/result pair together. A failed context read must never
    // expose a new selection backed by a null or previous calculation.
    selection=calculated.range.requestedStart&&calculated.range.requestedEnd?{startDate:calculated.range.requestedStart,endDate:calculated.range.requestedEnd}:requested;
    result=calculated;
    render();
    if(emitReport)report('calculate',result.range.count?'ok':'unavailable');
    return true;
  }
  function setDates(startDate,endDate){return guarded('dates',()=>{
    const context=getContext();
    if(!context)return false;
    return commitRange(context,startDate,endDate,true);
  });}
  function stepDate(which,delta){return guarded('step',()=>{
    if(!selection)return false;
    const context=getContext();
    if(!context)return false;
    const minuteMode=isMinuteContext(context);
    const dates=minuteMode
      ? [...new Set((context.daily||[]).map(row=>row?.date).filter(d=>typeof d==='string'&&d.length>=16))].sort()
      : [...new Set((context.daily||[]).map(row=>row?.date).filter(d=>typeof d==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(d)))].sort();
    if(!dates.length)return false;
    const current=which==='start'?selection.startDate:selection.endDate;
    let idx=dates.indexOf(current);
    if(idx===-1){
      idx=dates.findIndex(d=>d>=current);
      if(idx===-1)idx=dates.length-1;
    }
    const nextIdx=clamp(idx+delta,0,dates.length-1);
    const nextStart=which==='start'?dates[nextIdx]:selection.startDate;
    const nextEnd=which==='end'?dates[nextIdx]:selection.endDate;
    return commitRange(context,nextStart,nextEnd,true);
  });}
  function open(){return guarded('open',()=>{
    const context=getContext();
    if(!context?.displayBars?.length)return false;
    const next=barRange(context,context.visibleStart,context.visibleEnd-1);
    if(!next)return false;
    const {rect,hasViewport}=viewport();
    position=hasViewport
      ? {x:rect.left+(context.plot?.left||0)+16,y:rect.top+(context.plot?.top||0)+16}
      : {x:context.plot?.left||0,y:(context.plot?.top||0)+16};
    setDates(next.startDate,next.endDate);
    find('[data-asset-range-start]')?.focus?.({preventScroll:true});
    return true;
  });}
  function begin(event){return guarded('begin',()=>{
    if(event.button!==2)return false;
    const context=getContext(),p=point(event);
    if(!context||!context.daily?.length||!inPlot(p,context.plot))return false;
    if(floating||boxDrag||gesture){
      if(event.type!=='mousedown'&&!matchingPointer(event))return false;
      consume(event);return true;
    }
    consume(event);
    const index=indexAt(context,p.x);
    const initial=barRange(context,index,index);
    gesture={
      x:p.x,
      currentX:p.x,
      index,
      endIndex:index,
      pointerId:event.pointerId,
      previousSelection:selection?{...selection}:null,
      previousResult:result,
      previousPosition:position?{...position}:null,
    };
    suppressClick=true;
    suppressContextMenuUntil=Date.now()+60000;
    position=initialCardPosition(context,p.x);
    if(initial)commitRange(context,initial.startDate,initial.endDate,false);
    else render();
    report('begin');
    return true;
  });}
  function startBoxDrag(event,mode,node){
    const context=getContext();
    const bounds=selectionBarBounds(context);
    if(!bounds||!context.plot)return false;
    consume(event);
    const p=point(event);
    boxDrag={
      mode,
      node,
      id:event.pointerId,
      startX:p.x,
      originStartIdx:bounds.startIdx,
      originEndIdx:bounds.endIdx,
      lastStartIdx:bounds.startIdx,
      lastEndIdx:bounds.endIdx,
      previousSelection:selection?{...selection}:null,
      previousResult:result,
    };
    node.setPointerCapture?.(event.pointerId);
    render();
    report(`box_${mode}`);
    return true;
  }
  function move(event){return guarded('move',()=>{
    if(!matchingPointer(event))return false;
    if(floating){
      consume(event);
      const p=dragPoint(event);
      position={x:floating.x+p.x-floating.startX,y:floating.y+p.y-floating.startY};
      constrain();
      return true;
    }
    if(boxDrag){
      consume(event);
      const context=getContext();
      if(!context?.plot||!context.displayBars?.length)return true;
      const step=context.visibleEnd-context.visibleStart>1
        ? Math.abs(context.pixelAt(context.visibleStart+1)-context.pixelAt(context.visibleStart))||context.plot.width/Math.max(1,context.visibleEnd-context.visibleStart)
        : context.plot.width;
      const deltaBars=Math.round((point(event).x-boxDrag.startX)/Math.max(1,step));
      const maxIdx=context.displayBars.length-1;
      let nextStart=boxDrag.originStartIdx;
      let nextEnd=boxDrag.originEndIdx;
      if(boxDrag.mode==='move'){
        const span=boxDrag.originEndIdx-boxDrag.originStartIdx;
        nextStart=clamp(boxDrag.originStartIdx+deltaBars,0,Math.max(0,maxIdx-span));
        nextEnd=nextStart+span;
      }else if(boxDrag.mode==='left'){
        const raw=clamp(boxDrag.originStartIdx+deltaBars,0,maxIdx);
        nextStart=Math.min(raw,boxDrag.originEndIdx);
        nextEnd=Math.max(raw,boxDrag.originEndIdx);
      }else if(boxDrag.mode==='right'){
        const raw=clamp(boxDrag.originEndIdx+deltaBars,0,maxIdx);
        nextStart=Math.min(boxDrag.originStartIdx,raw);
        nextEnd=Math.max(boxDrag.originStartIdx,raw);
      }
      if(nextStart!==boxDrag.lastStartIdx||nextEnd!==boxDrag.lastEndIdx){
        boxDrag.lastStartIdx=nextStart;
        boxDrag.lastEndIdx=nextEnd;
        const next=barRange(context,nextStart,nextEnd);
        if(next)commitRange(context,next.startDate,next.endDate,false);
      }
      return true;
    }
    if(!gesture)return false;
    consume(event);
    const context=getContext();
    if(!context?.plot)return true;
    gesture.currentX=clamp(point(event).x,context.plot.left,context.plot.left+context.plot.width);
    const nextIndex=indexAt(context,gesture.currentX);
    if(nextIndex!==gesture.endIndex){
      gesture.endIndex=nextIndex;
      const next=barRange(context,gesture.index,nextIndex);
      if(next)return commitRange(context,next.startDate,next.endDate,false);
    }
    render();
    return true;
  });}
  function end(event){return guarded('end',()=>{
    if(!matchingPointer(event))return false;
    if(floating){consume(event);releaseFloating();render();return true;}
    if(boxDrag){consume(event);releaseBoxDrag();render();report('calculate',result?.range?.count?'ok':'unavailable');return true;}
    if(!gesture)return false;
    consume(event);
    const context=getContext();
    if(!context?.plot){gesture=null;render();return true;}
    const x=clamp(point(event).x,context.plot.left,context.plot.left+context.plot.width),start=gesture;
    gesture=null;
    suppressContextMenuUntil=Date.now()+400;
    const next=barRange(context,start.index,indexAt(context,x));
    if(next){
      if(!position)position=initialCardPosition(context,Math.min(start.x,x));
      commitRange(context,next.startDate,next.endDate,true);
      focusChart();
    }else{
      render();
    }
    return true;
  });}
  function handle(event){return guarded('interaction',()=>{
    const target=event.target;
    if(event.type==='keydown'&&event.key==='Escape'&&(gesture||selection||floating||boxDrag)){consume(event);if(gesture||floating||boxDrag)cancel();else clear();focusChart();return true;}
    if(event.type==='click'&&target?.closest?.('[data-asset-range-close]')){consume(event);return clear();}
    if(event.type==='click'&&target?.closest?.('[data-asset-range-ai]')){
      consume(event);
      if(typeof onAnalyzeRange==='function'&&selection&&result){
        onAnalyzeRange({selection:{...selection},result,context:getContext()});
        report('analyze');
        return true;
      }
      return false;
    }
    if(event.type==='click'&&target?.closest?.('[data-asset-range-step]')){
      const btn=target.closest('[data-asset-range-step]');
      const [which,rawDelta]=String(btn.dataset?.assetRangeStep||btn.getAttribute?.('data-asset-range-step')||'').split(':');
      const delta=Number(rawDelta);
      if((which==='start'||which==='end')&&Number.isFinite(delta)&&delta!==0){consume(event);return stepDate(which,delta);}
    }
    if(event.type==='change'&&target?.matches?.('[data-asset-range-start], [data-asset-range-end]')){const start=find('[data-asset-range-start]')?.value||'',end=find('[data-asset-range-end]')?.value||'';consume(event);setDates(start,end);find(target.matches('[data-asset-range-start]')?'[data-asset-range-start]':'[data-asset-range-end]')?.focus?.({preventScroll:true});return true;}
    if(event.type==='pointerdown'&&event.button===0&&target?.closest?.('[data-asset-range-drag]')&&!target?.closest?.('button')){
      if((floating||boxDrag||gesture)&&!matchingPointer(event))return false;
      consume(event);
      const p=dragPoint(event),node=target.closest('[data-asset-range-drag]');
      position ||= {x:0,y:0};
      floating={node,id:event.pointerId,startX:p.x,startY:p.y,...position};
      node.setPointerCapture?.(event.pointerId);
      render();
      return true;
    }
    if(event.type==='pointerdown'&&event.button===0&&target?.closest?.('[data-asset-range-selection]')){
      if(target?.closest?.('[data-asset-range-close]')){event.stopPropagation?.();return true;}
      if((floating||boxDrag||gesture)&&!matchingPointer(event))return false;
      const resizeNode=target.closest('[data-asset-range-resize]');
      if(resizeNode){
        const side=resizeNode.dataset?.assetRangeResize||resizeNode.getAttribute?.('data-asset-range-resize');
        if(side==='left'||side==='right')return startBoxDrag(event,side,resizeNode);
      }
      const moveNode=target.closest('[data-asset-range-box-move]')||target.closest('[data-asset-range-selection]');
      return startBoxDrag(event,'move',moveNode);
    }
    return Boolean(target?.closest?.('[data-asset-range-card]')?.matches?.('[data-asset-range-card]'));
  });}
  const targetInCard=event=>Boolean(event.target?.closest?.('[data-asset-range-card]'));
  const targetInSelection=event=>Boolean(event.target?.closest?.('[data-asset-range-selection]'));
  function capture(event){return guarded('capture',()=>{
    if(event.type==='lostpointercapture')return event.pointerId!=null&&(floating?.id===event.pointerId||boxDrag?.id===event.pointerId||gesture?.pointerId===event.pointerId)?cancel():false;
    if((floating||boxDrag||gesture)&&['mousedown','mousemove','mouseup'].includes(event.type)&&!matchingPointer(event)){consume(event);return true;}
    if((floating||boxDrag||gesture)&&['pointermove','mousemove'].includes(event.type))return move(event);
    if((floating||boxDrag||gesture)&&['pointerup','mouseup'].includes(event.type))return end(event);
    if(event.type==='pointercancel')return matchingPointer(event)?cancel():false;
    if(event.type==='blur')return cancel();
    if(targetInCard(event)){if(event.type==='pointerdown')return handle(event);return false;}
    if(targetInSelection(event)){
      if(event.type==='pointerdown'&&event.button===0)return handle(event);
      if(event.type==='mousedown'&&event.button===0){if(event.target?.closest?.('[data-asset-range-close]')){event.stopPropagation?.();return true;}consume(event);return true;}
    }
    if(['pointerdown','mousedown'].includes(event.type)){if(event.button===0)suppressClick=false;return begin(event);}
    if(['pointermove','mousemove'].includes(event.type))return move(event);
    if(['pointerup','mouseup'].includes(event.type))return end(event);
    if(event.type==='contextmenu'){
      const ctx=getContext();
      if(gesture||Date.now()<suppressContextMenuUntil||(ctx?.plot&&inPlot(point(event),ctx.plot))){
        if(!gesture)suppressContextMenuUntil=0;
        consume(event);
        return true;
      }
      return false;
    }
    if(event.type==='click'&&suppressClick){suppressClick=false;consume(event);return true;}
    return false;
  });}
  function restore(snapshot){return guarded('restore',()=>{
    const committedSelection=snapshot?.gesture?snapshot.gesture.previousSelection:snapshot?.selection;
    const committedPosition=snapshot?.gesture?snapshot.gesture.previousPosition:snapshot?.position;
    if(!committedSelection)return false;
    position=committedPosition?{...committedPosition}:null;
    return setDates(committedSelection.startDate,committedSelection.endDate);
  });}
  return {
    begin,move,end,open,setDates,clear,cancel,render,restore,handle,capture,
    getState:()=>({selection:selection?{...selection}:null,result,gesture:gesture?{...gesture}:null,position:position?{...position}:null,boxDrag:boxDrag?{mode:boxDrag.mode,originStartIdx:boxDrag.originStartIdx,originEndIdx:boxDrag.originEndIdx}:null}),
    dispose(){
      cancel();
      clear(false);
      detachPortalListeners();
      const body=host?.ownerDocument?.body;
      if(cardNode?.parentNode&&(portaled||cardNode.parentNode===body)){
        try{cardNode.parentNode.removeChild?.(cardNode);}catch{/* Cleanup must not throw. */}
      }
      portaled=false;
      cardNode=null;
      disposed=true;
    },
  };
}
