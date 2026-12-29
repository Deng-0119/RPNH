const $=id=>document.getElementById(id);
let data=null, serial=0;
const pretty=v=>v==null?'UNKNOWN / 未确认':typeof v==='string'?v:JSON.stringify(v,null,2);
function el(tag,text){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;}
function facts(id,obj){const n=$(id);n.replaceChildren();for(const [k,v] of Object.entries(obj)){n.append(el('dt',k),el('dd',pretty(v)));}}
function card(title,state,body,more){const n=el('article');n.className='card';const h=el('h3',title);const s=el('span',state);s.className='tag';n.append(h,s,el('p',body));if(more!==undefined)n.append(el('pre',pretty(more)));return n;}
function clear(){data=null;$('observation').hidden=true;$('selection').hidden=true;$('invocation').replaceChildren(new Option('Choose / 请选择',''));$('actions').replaceChildren();$('cards').replaceChildren();$('scope').replaceChildren();$('identity').replaceChildren();}
function validate(v){return v?.schema==='rpnh/selected_task_capability_facts/v1'&&v.read_only===true&&v.source?.task_ref?.logical_id&&Array.isArray(v.invocations)&&v.invocations.every(r=>r?.invocation_ref?.version_id&&Array.isArray(r.actions));}
async function observe(){
 const own=++serial;clear();$('load').disabled=true;$('status').textContent='Reading metadata… / 读取元数据中';
 try{
  const response=await fetch('/api/capability-facts',{method:'GET',cache:'no-store',credentials:'same-origin'});
  if(!response.ok)throw new Error('read_failed');
  const v=await response.json();if(own!==serial)return;if(!validate(v))throw new Error('read_failed');
  data=v;facts('scope',data.source);$('observation').hidden=false;
  for(const r of data.invocations){const role=r.execution_agent_ref?.logical_id??'UNKNOWN';const subject=r.subject_agent_ref?.logical_id??'UNKNOWN';$('invocation').append(new Option(role+' | subject '+subject+' | turn '+pretty(r.turn_sequence)+' | '+r.invocation_ref.version_id,r.invocation_ref.version_id));}
  $('status').textContent=data.invocations.length+' canonical invocation references. Explicitly select one; no current availability is asserted. / 请选择一个确版。';
 }catch{if(own===serial){clear();$('status').textContent='Unavailable; previous data cleared. Original Viewer and Registry Browser remain usable. / 读取失败，旧值已清除，可使用原查看入口。';}}
 finally{if(own===serial)$('load').disabled=false;}
}
function show(){
 $('selection').hidden=true;$('actions').replaceChildren();$('cards').replaceChildren();$('identity').replaceChildren();
 const r=data?.invocations.find(x=>x.invocation_ref.version_id===$('invocation').value);if(!r)return;
 facts('identity',{'Exact invocation / 确版调用':r.invocation_ref,'Subject role / 业务主体':r.subject_agent_ref,'Execution role / 执行主体':r.execution_agent_ref,'Operation binding / 绑定':r.operation_binding_ref,'Agent loop / 局部循环':r.agent_loop_ref,'Turn / 轮':r.turn_sequence,'Kind / 类型':r.invocation_kind,'Action association / 动作关联':r.action_association});
 $('cards').append(
  card('01 · Configured / 配置',r.configuration.state,'Use original workflow plan or plugin inspect. Configuration is not readiness. / 查看原配置；不推断就绪。'),
  card('02 · Registered / 登记目录',r.registered_catalog.state,'Exact registered catalog reference. To inspect its definition, deliberately choose this version in the original Registry Browser with existing access. / 原浏览器精确选择该目录，未自动读正文。',r.registered_catalog.ref),
  card('03 · Requested / 请求与呈现',r.request_observation.state,'Tool names in an actual request have not been observed by this view. No request body read. / 本页未核实际工具呈现列表。',r.request_observation.actual_exposed_tool_names),
  card('04 · Adopted / 动作和使用回件',r.action_association,'Recorded action versions only. Material-use receipt is not automatically classified as a Skill. / 仅原动作与实际阅读回件。 Actions: '+r.actions.length),
  card('05 · Current / 当前',r.live.state,'Historical selected-cut facts never imply current service availability or access. / 历史回件不能证明当前可用。'));
 if(r.delegated_parent_relation)$('cards').append(card(
  '06 · Parent-owned leaf / 父级委派子任务',
  r.delegated_parent_relation.state,
  'Exact selected-cut parent/child metadata, not an ordinary main action or proof of body delivery. / 原生父子确版元信息，不冒主动作或正文送达。',
  r.delegated_parent_relation));
 for(const a of r.actions){const d=el('details');d.append(el('summary','Turn action '+pretty(a.ordinal)+' · '+pretty(a.tool)+' · '+pretty(a.state)));d.append(el('pre',pretty(a)));$('actions').append(d);}
 if(!r.actions.length)$('actions').append(el('p','No exact action records are established for this invocation. / 此调用没有确立的动作记录，不推断未执行。'));
 $('selection').hidden=false;
}
$('load').addEventListener('click',observe);$('invocation').addEventListener('change',show);
