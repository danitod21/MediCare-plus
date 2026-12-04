(function(){
  var root=document.documentElement, media=matchMedia('(prefers-color-scheme: dark)');
  function read(key,fallback){try{return localStorage.getItem(key)||fallback;}catch(e){return fallback;}}
  function save(key,val){try{localStorage.setItem(key,val);}catch(e){}}
  function apply(){var pref=read('mc-theme','system');var dark=pref==='dark'||(pref==='system'&&media.matches);root.dataset.theme=dark?'dark':'light';root.dataset.bsTheme=root.dataset.theme;root.classList.toggle('motion-off',read('mc-motion','off')==='on');}
  apply();window.addEventListener('pageshow',apply);window.addEventListener('storage',function(e){if(e.key==='mc-theme'||e.key==='mc-motion')apply();});if(media.addEventListener)media.addEventListener('change',apply);
  document.addEventListener('DOMContentLoaded',function(){var select=document.getElementById('theme-select'),motion=document.getElementById('motion-toggle');if(select){select.value=read('mc-theme','system');select.addEventListener('change',function(){save('mc-theme',select.value);apply();});}if(motion){function state(){var paused=root.classList.contains('motion-off');motion.setAttribute('aria-pressed',String(paused));motion.textContent=paused?motion.dataset.resume:motion.dataset.pause;}state();motion.addEventListener('click',function(){save('mc-motion',root.classList.contains('motion-off')?'off':'on');apply();state();});}

  });
})();
