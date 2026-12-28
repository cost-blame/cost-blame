// Copy buttons, and the choice of where to install.
{
async function copy(button,label,text,done){
  const before=label.textContent;
  try{await navigator.clipboard.writeText(text);label.textContent=done;}
  catch{
    // Some browsers do not allow the above, such as those inside other apps.
    const box=document.body.appendChild(Object.assign(document.createElement("textarea"),{textContent:text}));
    box.style.cssText="position:fixed;top:0;opacity:0";box.select();
    const copied=document.execCommand("copy");
    box.remove();button.focus({preventScroll:true});
    label.textContent=copied?done:"Select it below";
    if(!copied&&button.matches(".agent")){getSelection().selectAllChildren(document.getElementById("prompt"));document.getElementById("prompt").scrollIntoView({block:"nearest"});}
  }
  setTimeout(()=>{label.textContent=before;},2500);
}
for(const b of document.querySelectorAll(".copy button"))b.onclick=()=>copy(b,b,b.previousElementSibling.textContent,"Copied");
for(const b of document.querySelectorAll(".agent"))b.onclick=()=>copy(b,b.lastChild,document.getElementById("prompt").textContent,"Copied");
for(const list of document.querySelectorAll("[role=tablist]")){
  const panels=[...list.parentElement.querySelectorAll("[data-name]")];
  const tabs=panels.map((panel,i)=>{
    const tab=list.appendChild(Object.assign(document.createElement("button"),{textContent:panel.dataset.name}));
    if(panel.dataset.logo)tab.insertAdjacentHTML("afterbegin",`<svg viewBox="0 0 24 24" aria-hidden="true"><use href="#logo-${panel.dataset.logo}"/></svg>`);
    tab.setAttribute("role","tab");panel.setAttribute("role","tabpanel");panel.setAttribute("aria-label",panel.dataset.name);
    tab.onclick=()=>pick(i);
    tab.onkeydown=(e)=>{const step={ArrowRight:1,ArrowLeft:-1}[e.key];if(step){const next=(i+step+tabs.length)%tabs.length;pick(next);tabs[next].focus();}};
    return tab;
  });
  function pick(shown){panels.forEach((panel,i)=>{panel.hidden=i!==shown;tabs[i].setAttribute("aria-selected",i===shown);tabs[i].tabIndex=i===shown?0:-1;});}
  pick(0);
}
}
