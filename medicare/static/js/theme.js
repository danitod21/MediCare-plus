(function(){
  var root=document.documentElement, media=matchMedia('(prefers-color-scheme: dark)');
  function read(key,fallback){try{return localStorage.getItem(key)||fallback;}catch(e){return fallback;}}
  function save(key,val){try{localStorage.setItem(key,val);}catch(e){}}
  function apply(){var pref=read('mc-theme','system');var dark=pref==='dark'||(pref==='system'&&media.matches);root.dataset.theme=dark?'dark':'light';root.dataset.bsTheme=root.dataset.theme;root.classList.toggle('motion-off',read('mc-motion','off')==='on');}
  apply();if(media.addEventListener)media.addEventListener('change',apply);
  document.addEventListener('DOMContentLoaded',function(){var select=document.getElementById('theme-select'),motion=document.getElementById('motion-toggle');if(select){select.value=read('mc-theme','system');select.addEventListener('change',function(){save('mc-theme',select.value);apply();});}if(motion){function state(){motion.setAttribute('aria-pressed',String(root.classList.contains('motion-off')));}state();motion.addEventListener('click',function(){save('mc-motion',root.classList.contains('motion-off')?'off':'on');apply();state();});}
  var nav=document.querySelector('.top');if(nav){var last=scrollY,anchor=last,dir=0,pending=false;addEventListener('scroll',function(){if(pending)return;pending=true;requestAnimationFrame(function(){pending=false;var y=Math.max(0,scrollY),d=y>last?1:y<last?-1:dir;if(d!==dir){anchor=last;dir=d;}last=y;if(nav.contains(document.activeElement))return;if(y<70||(d<0&&anchor-y>35))nav.classList.remove('compact');else if(d>0&&y>130&&y-anchor>35)nav.classList.add('compact');});},{passive:true});}
  });
})();
