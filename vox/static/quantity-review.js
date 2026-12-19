'use strict';
// This screen is an input method only. Its return value is always an editable suggestion.
const VoxQuantityReview = (() => {
  const pairs = [
    [13, 'thirteen', 30, 'thirty'], [14, 'fourteen', 40, 'forty'],
    [15, 'fifteen', 50, 'fifty'], [16, 'sixteen', 60, 'sixty'],
    [17, 'seventeen', 70, 'seventy'], [18, 'eighteen', 80, 'eighty'],
    [19, 'nineteen', 90, 'ninety']
  ];
  const expression = new RegExp('\\b('+pairs.flat().join('|')+')(?:\\s+|(?=kgs?\\b))(cases?|boxes|box|kilos?|kilograms?|kgs?|bags?|cartons?)\\b', 'gi');
  function risks(text) {
    const matches=[];
    for(const m of text.matchAll(expression)){
      const value=m[1].toLowerCase();
      const before=text.slice(0,m.index);
      if(/(?:hundred|thousand)(?:\s+and)?\s+$|[\d.+\/-]$/i.test(before))continue;
      const pair=pairs.find(p=>p.map(String).includes(value));
      if(!pair)continue;
      matches.push({start:m.index,end:m.index+m[1].length,unit:m[2],pair,heard:[String(pair[0]),pair[1]].includes(value)?pair[0]:pair[2]});
    }
    return matches;
  }
  function valid(value,unit) {
    if(!Number.isInteger(value)||value<1||value>500)return false;
    if(/^bag/i.test(unit))return value<=20;
    return !/^(?:kilo|kg)/i.test(unit)||value%25===0;
  }
  function render(text,items,values) {
    let out=text;
    for(let i=items.length-1;i>=0;--i){
      const {start,end,unit}=items[i];
      if(!valid(values[i],unit))throw Error('Check each spoken amount first.');
      out=out.slice(0,start)+values[i]+out.slice(end);
    }
    return out;
  }
  async function choose(text) {
    const items=risks(text);
    if(!items.length)return text;
    return new Promise(resolve=>{
      const dlg=document.createElement('dialog');
      dlg.className='number-check';
      dlg.setAttribute('aria-label','Check spoken numbers');
      const content=(tag,t,parent=dlg)=>{
        const node=document.createElement(tag);
        node.textContent=t;parent.append(node);return node;
      };
      content('h2','Check spoken numbers');
      content('p','Choose the amount you meant or type a different number. You can review the text before sending.');
      content('blockquote',text);
      const selected=new Array(items.length).fill(null);
      for(const [i,entry] of items.entries()){
        const row=content('fieldset','');
        const pair=entry.pair;
        content('legend','Heard '+entry.heard+' '+entry.unit,row);
        const manual=document.createElement('input');
        manual.type='text';
        manual.inputMode='numeric';
        manual.autocomplete='off';
        const rule=/^(?:kilo|kg)/i.test(entry.unit)?'25 to 500 in steps of 25':/^bag/i.test(entry.unit)?'1 to 20':'1 to 500';
        function pick(n,button=null){
          selected[i]=valid(n,entry.unit)?n:null;
          for(const el of row.querySelectorAll('button'))el.setAttribute('aria-pressed',String(button===el));
          manual.setAttribute('aria-invalid',String(Boolean(manual.value)&&selected[i]===null));
          apply.disabled=selected.includes(null);
        }
        for(const j of [0,2]){
          const option=content('button',pair[j]+' · '+pair[j+1],row);
          option.type='button';
          option.setAttribute('aria-pressed','false');
          option.disabled=!valid(pair[j],entry.unit);
          option.onclick=()=>{
            manual.value='';
            pick(pair[j],option);
          };
        }
        const label=content('label','Other amount in '+entry.unit+' ('+rule+')',row);
        label.append(manual);
        manual.oninput=()=>pick(/^[1-9]\d{0,2}$/.test(manual.value)?Number(manual.value):null);
      }
      const apply=content('button','Review text');
      apply.disabled=true;
      const discard=content('button','Discard');
      discard.autofocus=true;
      apply.onclick=()=>dlg.close('ok');
      discard.onclick=()=>dlg.close();
      const hide=()=>{if(document.hidden && dlg.open)dlg.close();};
      document.addEventListener('visibilitychange',hide);
      dlg.onclose=()=>{
        document.removeEventListener('visibilitychange',hide);
        dlg.remove();
        resolve(dlg.returnValue==='ok'?render(text,items,selected):'');
      };
      document.body.append(dlg);
      dlg.showModal();
    });
  }
  return {risks,render,choose};
})();
if(typeof module!=='undefined')module.exports=VoxQuantityReview;
