/* UI only: no network writes, clinical state, notification or service-worker changes. */
(function () {
  'use strict';
  const root = document.documentElement;
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const scene = document.getElementById('heroScroll');
  const stage = document.getElementById('heroStage');
  const art = document.getElementById('heroArt');
  const shell = document.getElementById('mc-shell');
  const stories = Array.from(document.querySelectorAll('.mc-landing .story'));
  const depths = scene ? Array.from(scene.querySelectorAll('[data-depth]')) : [];
  const progressBar = document.getElementById('scrollProgress');
  const percent = document.getElementById('scrollPercent');
  let queued = false;
  function allowed() { return !reduced.matches && !root.classList.contains('motion-off'); }
  function update() {
    queued = false;
    const active = allowed();
    const pinned = active && (innerWidth > 850 ? innerHeight > 650 : innerHeight > 690);
    if (shell && shell.classList.contains('mc-public-header')) shell.classList.toggle('condensed', active && scrollY > 100 && !shell.contains(document.activeElement));
    if (!scene || !stage) return;
    if (!root.classList.contains('mc-motion-ready')) root.classList.add('mc-motion-ready');
    scene.classList.toggle('mc-active', pinned);
    const span = Math.max(1, scene.offsetHeight - stage.offsetHeight);
    const p = pinned ? Math.max(0, Math.min(1, -scene.getBoundingClientRect().top / span)) : 0;
    const y = p * (innerWidth <= 850 ? .7 : 1);
    if (art) art.style.transform = pinned ? `translate3d(0,${-18*y}px,0)` : '';
    depths.forEach(el => { const d = Number(el.dataset.depth); el.style.transform = pinned ? `translate3d(${d*y*.24}px,${d*y}px,0)` : ''; });
    if (progressBar) progressBar.style.width = `${p*100}%`;
    if (percent) percent.textContent = `${Math.round(p*100)}%`;
    stories.forEach(el => {
      const f = active ? Math.max(0, Math.min(1, (innerHeight-el.getBoundingClientRect().top)/(innerHeight*.62))) : 1;
      el.style.setProperty('--story-y', `${(1-f)*27}px`);
      // Leave copy readable even before the reveal; content never depends on motion.
      el.style.setProperty('--story-opacity', String(.65+.35*f));
      const illustration = el.querySelector('.story-art');
      if (illustration) illustration.style.transform = active ? `translateY(${(1-f)*14}px)` : '';
    });
  }
  function schedule() { if (!queued) { queued = true; requestAnimationFrame(update); } }
  addEventListener('scroll', schedule, {passive:true});
  addEventListener('resize', schedule, {passive:true});
  addEventListener('pageshow', schedule);
  reduced.addEventListener && reduced.addEventListener('change', schedule);
  // Sync immediately if appearance/motion changes (including back/forward navigation).
  new MutationObserver(schedule).observe(root, {attributes:true,attributeFilter:['class','data-theme']});
  document.addEventListener('pointermove', e => {
    if (e.pointerType !== 'mouse' || !allowed()) return;
    const el = e.target.closest('.mc-glass'); if (!el) return;
    const r = el.getBoundingClientRect();
    el.style.setProperty('--mx', `${e.clientX-r.left}px`);
    el.style.setProperty('--my', `${e.clientY-r.top}px`);
  }, {passive:true});
  if (allowed() && document.getElementById('main')?.animate) {
    document.getElementById('main').animate([{opacity:.92},{opacity:1}], {duration:200,easing:'ease-out'});
  }
  update();
}());
