'use strict';

const root = document.documentElement;
const menu = document.querySelector('.menu');
const nav = document.querySelector('#nav');
const theme = document.querySelector('#theme');
const status = document.querySelector('#status');
const quantity = document.querySelector('#quantity');
const refill = document.querySelector('#refill');
const doseButtons = document.querySelectorAll('[data-dose]');
const initialQuantity = quantity.textContent;

function setMenu(open) {
  menu.setAttribute('aria-expanded', String(open));
  nav.classList.toggle('open', open);
}

menu.addEventListener('click', () => setMenu(menu.getAttribute('aria-expanded') === 'false'));
nav.addEventListener('click', event => {
  const link = event.target.closest('a');
  if (!link || !nav.classList.contains('open')) return;
  const section = document.querySelector(link.hash);
  setMenu(false);
  section.setAttribute('tabindex', '-1');
  section.focus({ preventScroll: true });
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && menu.getAttribute('aria-expanded') === 'true') {
    setMenu(false);
    menu.focus();
  }
});

function syncTheme() {
  theme.setAttribute('aria-pressed', String(root.dataset.theme === 'dark'));
}
new MutationObserver(syncTheme).observe(root, { attributes: true, attributeFilter: ['data-theme'] });
syncTheme();
theme.addEventListener('click', () => {
  const next = root.dataset.theme === 'dark' ? 'light' : 'dark';
  try { localStorage.setItem('mc-theme', next); } catch {}
  root.dataset.theme = next;
  root.dataset.bsTheme = next;
});

doseButtons.forEach(button => button.addEventListener('click', () => {
  status.textContent = button.textContent;
  status.dataset.status = button.dataset.dose;
  doseButtons.forEach(item => item.setAttribute('aria-pressed', String(item === button)));
  const taken = button.dataset.dose === 'taken';
  quantity.textContent = taken ? quantity.dataset.taken : initialQuantity;
  refill.hidden = !taken;
}));
