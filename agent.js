const full=document.querySelector('#full'),promptText=full.querySelector('.prompt');
document.querySelectorAll('.start,.cap button').forEach(button=>{
 button.hidden=false;
 const status=button.closest('section').querySelector('[role=status]');
 button.onclick=async()=>{
 try{await navigator.clipboard.writeText(promptText.textContent);status.textContent='Copied. Paste into your agent and attach your log, or add “Show me a demo”.'}
 catch{full.open=true;const range=document.createRange();range.selectNodeContents(promptText);const sel=window.getSelection();sel.removeAllRanges();sel.addRange(range);full.scrollIntoView();full.before(status);status.textContent='Prompt selected. Use Copy on your device, then paste into your agent.'}
 }
})
document.querySelector('a[href="#full"]').addEventListener('click', () => { full.open = true; });
